<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";

const props = withDefaults(defineProps<{
  title?: string | null;
  columns: string[];
  rows: unknown[][];
  progressive?: boolean;
  rowBatchSize?: number;
  layout?: "data" | "document";
}>(), {
  title: null,
  progressive: false,
  rowBatchSize: 4,
  layout: "data",
});

const visibleRowCount = ref(props.progressive ? 0 : props.rows.length);
let revealTimer: ReturnType<typeof setTimeout> | null = null;
const visibleRows = computed(() => props.rows.slice(0, visibleRowCount.value));
const isRevealing = computed(
  () => props.progressive && visibleRowCount.value < props.rows.length,
);

watch(
  () => [props.rows, props.progressive, props.rowBatchSize] as const,
  () => startReveal(),
  { deep: true },
);

onBeforeUnmount(clearRevealTimer);

function startReveal(): void {
  clearRevealTimer();
  if (!props.progressive || typeof window === "undefined") {
    visibleRowCount.value = props.rows.length;
    return;
  }
  visibleRowCount.value = 0;
  scheduleNextBatch();
}

function scheduleNextBatch(): void {
  if (visibleRowCount.value >= props.rows.length) return;
  revealTimer = setTimeout(() => {
    visibleRowCount.value = Math.min(
      props.rows.length,
      visibleRowCount.value + Math.max(1, props.rowBatchSize),
    );
    scheduleNextBatch();
  }, 60);
}

function clearRevealTimer(): void {
  if (revealTimer !== null) {
    clearTimeout(revealTimer);
    revealTimer = null;
  }
}

startReveal();

function cellText(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "-";
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}
</script>

<template>
  <section class="result-table" :class="{ 'result-table--document': layout === 'document' }" :aria-label="props.title || '结构化查询结果'" :aria-busy="isRevealing">
    <header v-if="props.title && layout !== 'document'" class="result-table__head">
      <strong>{{ props.title }}</strong>
      <span>{{ isRevealing ? `${visibleRowCount}/${props.rows.length}` : props.rows.length }} 行</span>
    </header>
    <div
      class="result-table__scroll"
      tabindex="0"
      aria-label="表格内容，可横向滚动查看所有列"
    >
      <table>
        <caption class="sr-only">{{ props.title || '表格数据' }}</caption>
        <colgroup v-if="layout === 'document' && columns.length === 2">
          <col class="result-table__subject-column">
          <col>
        </colgroup>
        <thead>
          <tr>
            <th v-for="(column, columnIndex) in props.columns" :key="`${columnIndex}-${column}`" :title="column" scope="col">
              {{ column }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="props.rows.length === 0 && !isRevealing">
            <td :colspan="Math.max(props.columns.length, 1)" class="empty-cell">暂无结构化数据</td>
          </tr>
          <tr
            v-for="(row, rowIndex) in visibleRows"
            v-else
            :key="rowIndex"
            class="result-table__row"
          >
            <td
              v-for="(column, columnIndex) in props.columns"
              :key="`${rowIndex}-${columnIndex}`"
              :title="cellText(row[columnIndex])"
            >
              {{ cellText(row[columnIndex]) }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="layout === 'document'" class="result-table__scroll-hint">左右滑动查看完整表格</p>
  </section>
</template>

<style scoped>
.result-table {
  width: 100%;
  min-width: 0;
  margin-top: 0.85rem;
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface-soft);
  overflow: hidden;
}

.result-table__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  border-bottom: 1px solid var(--c-border);
  background: var(--c-surface-2);
  padding: 10px 12px;
}

.result-table__head strong {
  min-width: 0;
  color: var(--c-text);
  font-size: 13px;
  font-weight: 800;
  line-height: 1.5;
  overflow-wrap: anywhere;
  white-space: normal;
}

.result-table__head span {
  flex: none;
  color: var(--c-text-muted);
  font-size: 12px;
  font-weight: 700;
}

.result-table__scroll {
  max-width: 100%;
  overflow-x: auto;
  overflow-y: hidden;
  padding-bottom: 2px;
  overscroll-behavior-inline: contain;
  scrollbar-color: var(--c-text-muted) var(--c-surface-2);
  scrollbar-width: auto;
}

.result-table__scroll::-webkit-scrollbar {
  height: 14px;
}

.result-table__scroll:focus-visible {
  outline: var(--focus-outline);
  outline-offset: -3px;
}

.result-table__scroll::-webkit-scrollbar-track {
  border-top: 1px solid var(--c-border);
  background: var(--c-surface-2);
}

.result-table__scroll::-webkit-scrollbar-thumb {
  border: 3px solid var(--c-surface-2);
  border-radius: 999px;
  background: var(--c-text-muted);
}

.result-table__scroll::-webkit-scrollbar-thumb:hover {
  background: var(--c-text-sub);
}

table {
  width: max-content;
  min-width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

th,
td {
  min-width: 140px;
  max-width: 360px;
  border-bottom: 1px solid var(--c-border);
  padding: 9px 11px;
  text-align: left;
  vertical-align: top;
  overflow-wrap: anywhere;
  word-break: normal;
}

th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--c-surface-2);
  color: var(--c-text);
  font-weight: 800;
  line-height: 1.45;
  white-space: normal;
}

td {
  color: var(--c-text);
  line-height: 1.55;
  white-space: pre-wrap;
}

tbody tr:hover td {
  background: var(--c-brand-soft);
}

tbody tr:last-child td {
  border-bottom: 0;
}

.result-table__row {
  animation: table-row-reveal 180ms ease-out both;
}

@keyframes table-row-reveal {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@media (prefers-reduced-motion: reduce) {
  .result-table__row {
    animation: none;
  }
}

.empty-cell {
  color: var(--c-text-muted);
  text-align: center;
}

.result-table--document {
  container-type: inline-size;
  margin-top: 0;
  border-radius: var(--r-md);
}

.result-table--document table {
  width: 100%;
  min-width: 520px;
  table-layout: fixed;
  font-size: 14px;
}

.result-table__subject-column {
  width: 32%;
}

.result-table--document th,
.result-table--document td {
  min-width: 0;
  max-width: none;
  padding: var(--sp-3) var(--sp-4);
  line-height: 1.75;
}

.result-table--document th {
  font-weight: 650;
}

.result-table--document td + td,
.result-table--document th + th {
  border-left: 1px solid var(--c-border);
}

.result-table--document tbody tr:nth-child(even) {
  background: color-mix(in srgb, var(--c-surface-2) 35%, var(--c-surface-soft));
}

.result-table__scroll-hint {
  display: none;
  margin: 0;
  border-top: 1px solid var(--c-border);
  padding: var(--sp-2) var(--sp-3);
  color: var(--c-text-muted);
  font-size: 12px;
  line-height: 1.5;
}

@container (max-width: 519px) {
  .result-table__scroll-hint {
    display: block;
  }
}

@media (max-width: 720px) {
  th,
  td {
    min-width: 124px;
    max-width: 280px;
    padding: 8px 9px;
    font-size: 12px;
  }

  .result-table--document th,
  .result-table--document td {
    padding: var(--sp-3);
    font-size: 14px;
  }
}
</style>
