<script setup lang="ts">
import { AlertCircle, CheckCircle2, CircleDashed } from "@lucide/vue";

import type { AnalysisTrace } from "@shared/analytics";

defineProps<{ trace: AnalysisTrace }>();

const iconFor = {
  completed: CheckCircle2,
  skipped: CircleDashed,
  degraded: AlertCircle,
} as const;
</script>

<template>
  <details class="evidence-trace">
    <summary>
      <span>分析过程</span>
      <b>{{ trace.trust_level }} · {{ trace.steps.length }} 步</b>
    </summary>
    <ol>
      <li v-for="step in trace.steps" :key="step.step_id" :data-status="step.status">
        <component :is="iconFor[step.status]" :size="16" aria-hidden="true" />
        <div>
          <strong>{{ step.label }}</strong>
          <p>{{ step.summary }}</p>
        </div>
      </li>
    </ol>
    <p v-if="trace.limitations.length" class="evidence-trace__limits">
      限制：{{ trace.limitations.join("；") }}
    </p>
  </details>
</template>

<style scoped>
.evidence-trace {
  border: var(--border-width) solid var(--c-border);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.55);
  padding: 11px 13px;
}

.evidence-trace summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  cursor: pointer;
  color: var(--c-text);
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}

.evidence-trace summary b {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
}

.evidence-trace ol {
  display: grid;
  gap: 9px;
  margin: 13px 0 0;
  padding: 0;
  list-style: none;
}

.evidence-trace li {
  display: grid;
  grid-template-columns: 18px 1fr;
  gap: 8px;
  color: var(--c-brand-link);
}

.evidence-trace li[data-status="degraded"] {
  color: var(--c-warning);
}

.evidence-trace li[data-status="skipped"] {
  color: var(--c-text-sub);
}

.evidence-trace strong,
.evidence-trace p {
  margin: 0;
}

.evidence-trace strong {
  color: var(--c-text);
  font-size: var(--text-caption);
}

.evidence-trace li p,
.evidence-trace__limits {
  margin-top: 2px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.55;
}

.evidence-trace__limits {
  border-top: var(--border-width) solid var(--c-border);
  padding-top: 9px;
}
</style>
