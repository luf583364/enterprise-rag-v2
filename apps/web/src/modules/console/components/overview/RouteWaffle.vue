<script setup lang="ts">
import { computed } from "vue";

import type { DashboardRouteShare } from "./dashboardModel";

const props = defineProps<{ items: DashboardRouteShare[] }>();
const emit = defineEmits<{ select: [routeId: string] }>();

const colors = ["#244e3e", "#3f745f", "#6f9483", "#a7b8ae", "#d4d8d2"];
const dots = computed(() =>
  props.items
    .flatMap((item, itemIndex) =>
      Array.from({ length: item.value }, () => ({
        routeId: item.id,
        color: colors[itemIndex % colors.length],
      })),
    )
    .slice(0, 100),
);
</script>

<template>
  <div class="waffle-wrap">
    <div class="waffle" aria-hidden="true">
      <span
        v-for="(dot, index) in dots"
        :key="`${dot.routeId}-${index}`"
        :style="{ backgroundColor: dot.color }"
      />
    </div>
    <div class="route-list" aria-label="路由构成明细">
      <button
        v-for="(item, index) in items"
        :key="item.id"
        type="button"
        @click="emit('select', item.id)"
      >
        <i :style="{ backgroundColor: colors[index % colors.length] }" aria-hidden="true" />
        <span><strong>{{ item.label }}</strong><small>{{ item.description }}</small></span>
        <b>{{ item.value }}%</b>
      </button>
    </div>
  </div>
</template>

<style scoped>
.waffle-wrap {
  display: grid;
  grid-template-columns: minmax(170px, 0.72fr) minmax(220px, 1fr);
  gap: 24px;
  align-items: center;
}
.waffle {
  display: grid;
  grid-template-columns: repeat(10, 1fr);
  gap: 5px;
  width: min(100%, 230px);
  aspect-ratio: 1;
}
.waffle span {
  border-radius: 50%;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.42);
}
.route-list {
  display: grid;
  gap: 5px;
}
.route-list button {
  display: grid;
  grid-template-columns: 9px 1fr auto;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 44px;
  padding: 7px 8px;
  border: 0;
  border-bottom: 1px solid var(--console-border);
  border-radius: 5px;
  background: transparent;
  color: var(--console-text-primary);
  text-align: left;
  cursor: pointer;
}
.route-list button:hover,
.route-list button:focus-visible {
  background: var(--console-primary-soft);
  outline: none;
}
.route-list i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.route-list span {
  display: grid;
  gap: 2px;
}
.route-list strong {
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}
.route-list small {
  overflow: hidden;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.route-list b {
  font-size: 15px;
  font-variant-numeric: tabular-nums;
}
@media (max-width: 520px) {
  .waffle-wrap {
    grid-template-columns: 1fr;
  }
  .waffle {
    margin: 0 auto;
  }
}
</style>
