<script setup lang="ts">
withDefaults(
  defineProps<{ tone?: "neutral" | "info" | "success" | "warning" | "danger" | "purple" }>(),
  { tone: "neutral" },
);
</script>

<template>
  <span class="badge" :class="`tone-${tone}`"><slot /></span>
</template>

<style scoped>
.badge {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 8px;
  border-radius: var(--r-xs);
  font-size: var(--text-caption);
  white-space: nowrap;
}
.tone-neutral {
  background: var(--console-neutral-soft);
  color: var(--console-neutral);
}
.tone-info {
  background: var(--console-primary-soft);
  color: var(--console-primary-ink);
}
.tone-success {
  background: var(--console-success-soft);
  color: var(--console-success);
}
.tone-warning {
  background: var(--console-warning-soft);
  color: var(--console-warning);
}
.tone-danger {
  background: var(--console-danger-soft);
  color: var(--console-danger);
}
.tone-purple {
  background: var(--console-purple-soft);
  color: var(--console-purple);
}
</style>
