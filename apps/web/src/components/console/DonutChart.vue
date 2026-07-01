<script setup lang="ts">
import { computed } from "vue";

import type { DonutItem } from "@/types/observability";

const props = defineProps<{
  title: string;
  items: DonutItem[];
}>();

const total = computed(() => props.items.reduce((sum, item) => sum + item.value, 0));

const background = computed(() => {
  if (!total.value) {
    return "conic-gradient(#e2e6ed 0deg 360deg)";
  }
  let start = 0;
  const segments = props.items.map((item) => {
    const degrees = (item.value / total.value) * 360;
    const end = start + degrees;
    const segment = `${item.color} ${start.toFixed(2)}deg ${end.toFixed(2)}deg`;
    start = end;
    return segment;
  });
  return `conic-gradient(${segments.join(", ")})`;
});
</script>

<template>
  <article class="donut-card">
    <header>
      <h3>{{ title }}</h3>
      <span>{{ total }}</span>
    </header>
    <div class="donut-row">
      <div class="donut" :style="{ background }">
        <strong>{{ total }}</strong>
      </div>
      <ul>
        <li v-for="item in items" :key="item.label">
          <i :style="{ background: item.color }" />
          <span>{{ item.label }}</span>
          <strong>{{ item.value }}</strong>
        </li>
        <li v-if="!items.length" class="empty">No data</li>
      </ul>
    </div>
  </article>
</template>

<style scoped>
.donut-card {
  min-width: 0;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  padding: var(--sp-4);
  box-shadow: var(--shadow-card);
}

header,
li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
}

h3 {
  margin: 0;
  color: var(--c-text);
  font-size: 15px;
}

header span {
  color: var(--c-text-subtle);
  font-size: 12px;
}

.donut-row {
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr);
  gap: var(--sp-4);
  align-items: center;
  margin-top: var(--sp-4);
}

.donut {
  display: grid;
  place-items: center;
  width: 112px;
  height: 112px;
  border-radius: 50%;
}

.donut::before {
  content: "";
  position: absolute;
}

.donut strong {
  display: grid;
  place-items: center;
  width: 66px;
  height: 66px;
  border-radius: 50%;
  background: var(--c-surface);
  color: var(--c-text);
  font-size: 18px;
}

ul {
  display: grid;
  gap: 7px;
  min-width: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}

li {
  color: var(--c-text-muted);
  font-size: 12px;
}

li i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: 0 0 auto;
}

li span {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

li strong {
  color: var(--c-text);
}

li.empty {
  justify-content: center;
  color: var(--c-text-subtle);
}
</style>
