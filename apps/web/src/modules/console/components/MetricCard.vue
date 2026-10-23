<script setup lang="ts">
import { computed } from "vue";

import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";

type Tone = "blue" | "success" | "warning" | "danger" | "purple";

const props = withDefaults(
  defineProps<{
    icon: string;
    label: string;
    value: string | number;
    delta?: string;
    deltaUp?: boolean;
    tone?: Tone;
  }>(),
  { tone: "blue", delta: "", deltaUp: true },
);

const deltaClass = computed(() => (props.deltaUp ? "up" : "down"));
</script>

<template>
  <article class="metric" :class="`tone-${tone}`">
    <span class="ic"><ConsoleIcon :name="icon" :size="20" /></span>
    <div class="body">
      <div class="label">{{ label }}</div>
      <div class="value">{{ value }}</div>
      <div v-if="delta" class="delta" :class="deltaClass">
        <span>{{ deltaUp ? "↑" : "↓" }}</span> {{ delta }}
      </div>
    </div>
  </article>
</template>

<style scoped>
.metric {
  position: relative;
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  min-height: 82px;
  gap: 10px;
  padding: 12px 14px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  overflow: hidden;
  transition:
    transform 0.2s ease,
    border-color 0.2s ease,
    box-shadow 0.2s ease,
    background 0.2s ease;
}

.metric::before {
  content: "";
  position: absolute;
  inset: 0;
  background: linear-gradient(135deg, rgba(var(--c-brand-rgb), 0.08), transparent 46%);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.metric:hover {
  transform: translateY(-2px);
  border-color: rgba(var(--c-brand-rgb), 0.3);
  background: var(--c-surface-soft);
  box-shadow: 0 9px 20px rgba(31, 31, 26, 0.07);
}

.metric:hover::before {
  opacity: 1;
}

.ic {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  transition: transform 0.2s ease, box-shadow 0.2s ease;
}

.metric:hover .ic {
  transform: translateY(-1px);
  box-shadow: 0 5px 12px rgba(31, 31, 26, 0.07);
}

.tone-blue .ic {
  color: var(--console-primary-ink);
  background: var(--console-primary-soft);
}

.tone-success .ic {
  color: var(--console-success);
  background: var(--console-success-soft);
}

.tone-warning .ic {
  color: var(--console-warning);
  background: var(--console-warning-soft);
}

.tone-danger .ic {
  color: var(--console-danger);
  background: var(--console-danger-soft);
}

.tone-purple .ic {
  color: var(--console-purple);
  background: var(--console-purple-soft);
}

.body {
  flex: 1 1 120px;
  min-width: 0;
}

.label {
  color: var(--console-text-secondary);
  font-size: var(--text-label);
  line-height: 1.35;
}

.value {
  margin-top: 5px;
  color: var(--console-text-primary);
  font-size: 23px;
  font-weight: var(--weight-semibold);
  line-height: 1.1;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
  transition: color 0.2s ease, transform 0.2s ease;
}

.metric:hover .value {
  color: var(--console-primary-ink);
  transform: none;
}

.delta {
  margin-top: 5px;
  font-size: var(--text-caption);
}

.delta.up {
  color: var(--console-success);
}

.delta.down {
  color: var(--console-danger);
}
</style>
