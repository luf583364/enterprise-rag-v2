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
  display: flex;
  align-items: flex-start;
  min-height: 96px;
  gap: 12px;
  padding: 15px 16px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.metric:hover {
  border-color: var(--console-border-strong);
  box-shadow: var(--console-card-shadow-soft);
}

.ic {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 10px;
}

.tone-blue .ic {
  color: var(--console-primary);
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
  min-width: 0;
}

.label {
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.35;
}

.value {
  margin-top: 7px;
  color: var(--console-text-primary);
  font-size: 27px;
  font-weight: 760;
  line-height: 1.1;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.delta {
  margin-top: 5px;
  font-size: 12px;
}

.delta.up {
  color: var(--console-success);
}

.delta.down {
  color: var(--console-danger);
}
</style>
