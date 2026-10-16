<script setup lang="ts">
import { computed } from "vue";

import { businessDisplayLabel } from "./businessDisplay";
import type { AnswerBlockV1, MetricGridBlockV1 } from "@shared/answer-view-model";

const props = withDefaults(
  defineProps<{
    block: AnswerBlockV1;
    schemaVersion?: "answer-view-model.v1" | "answer-view-model.v2";
  }>(),
  { schemaVersion: "answer-view-model.v1" },
);
const metricBlock = computed(() =>
  props.block.kind === "metric_grid" ? (props.block as MetricGridBlockV1) : null,
);

const trendLabel = {
  up: "上升",
  down: "下降",
  flat: "持平",
  unknown: "无趋势",
} as const;

function showSeparateUnit(unit: string | null | undefined): boolean {
  return props.schemaVersion === "answer-view-model.v1" && Boolean(unit);
}
</script>

<template>
  <section v-if="metricBlock" class="metric-block" :aria-labelledby="`${block.block_id}-title`">
    <header>
      <div>
        <p>关键指标</p>
        <h2 :id="`${block.block_id}-title`">{{ businessDisplayLabel(block.label, "指标概览") }}</h2>
      </div>
      <span>{{ metricBlock.items.length }} 项</span>
    </header>
    <dl>
      <div v-for="item in metricBlock.items" :key="item.metric_id">
        <dt>{{ businessDisplayLabel(item.label, "受治理指标") }}</dt>
        <dd>
          <strong>{{ item.formatted_value }}</strong>
          <span v-if="showSeparateUnit(item.unit)">{{ item.unit }}</span>
        </dd>
        <p :class="`trend-${item.trend}`">
          {{ trendLabel[item.trend] }}
          <span v-if="item.comparison_text"> · {{ item.comparison_text }}</span>
        </p>
      </div>
    </dl>
  </section>
</template>

<style scoped>
.metric-block {
  min-width: 0;
}

header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 10px;
}

header p {
  margin: 0 0 4px;
  color: var(--c-brand);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.08em;
}

header h2 {
  margin: 0;
  font-size: var(--text-section);
}

header > span {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

dl {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 12px;
  margin: 0;
}

dl > div {
  min-width: 0;
  border: var(--panel-border);
  border-radius: var(--r-lg);
  background: var(--panel-bg);
  padding: 15px 16px;
  box-shadow: var(--panel-shadow-soft);
}

dt {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

dd {
  display: flex;
  align-items: baseline;
  gap: 5px;
  margin: 6px 0 0;
}

dd strong {
  font-size: var(--text-title);
  line-height: 1.2;
  overflow-wrap: anywhere;
}

dd span,
dl p {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

dl p {
  margin: 7px 0 0;
}

.trend-up {
  color: var(--c-success);
}

.trend-down {
  color: var(--c-danger);
}
</style>
