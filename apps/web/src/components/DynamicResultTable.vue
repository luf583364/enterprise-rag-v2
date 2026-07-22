<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";

const props = withDefaults(defineProps<{
  title?: string | null;
  columns: string[];
  rows: unknown[][];
  progressive?: boolean;
  rowBatchSize?: number;
}>(), {
  title: null,
  progressive: false,
  rowBatchSize: 1,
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
  }, 90);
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
  <section class="result-table" aria-label="结构化查询结果" :aria-busy="isRevealing">
    <header v-if="props.title" class="result-table__head">
      <strong>{{ props.title }}</strong>
      <span>{{ isRevealing ? `${visibleRowCount}/${props.rows.length}` : props.rows.length }} 行</span>
    </header>
    <div
      class="result-table__scroll"
      tabindex="0"
      aria-label="表格内容，可横向滚动查看所有列"
    >
      <table>
        <thead>
          <tr>
            <th v-for="column in props.columns" :key="column" :title="column">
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
              :key="`${rowIndex}-${column}`"
              :title="cellText(row[columnIndex])"
            >
              {{ cellText(row[columnIndex]) }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.result-table {
  width: 100%;
  min-width: 0;
  margin-top: 0.85rem;
  border: 1px solid rgba(31, 35, 32, 0.1);
  border-radius: 12px;
  background: #fffefa;
  overflow: hidden;
}

.result-table__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  border-bottom: 1px solid rgba(31, 35, 32, 0.08);
  background: #f7f5ef;
  padding: 10px 12px;
}

.result-table__head strong {
  min-width: 0;
  color: #242621;
  font-size: 13px;
  font-weight: 800;
  line-height: 1.5;
  overflow-wrap: anywhere;
  white-space: normal;
}

.result-table__head span {
  flex: none;
  color: #77776f;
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
  scrollbar-gutter: stable;
  scrollbar-width: auto;
}

.result-table__scroll::-webkit-scrollbar {
  height: 14px;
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
  border-bottom: 1px solid rgba(31, 35, 32, 0.08);
  padding: 9px 11px;
  text-align: left;
  vertical-align: top;
  overflow-wrap: anywhere;
  word-break: break-word;
}

th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: #f4f2eb;
  color: #555951;
  font-weight: 800;
  line-height: 1.45;
  white-space: normal;
}

td {
  color: #2a2c27;
  line-height: 1.55;
  white-space: pre-wrap;
}

tbody tr:hover td {
  background: #f8fbf8;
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
  color: #8a887e;
  text-align: center;
}

@media (max-width: 720px) {
  th,
  td {
    min-width: 124px;
    max-width: 280px;
    padding: 8px 9px;
    font-size: 12px;
  }
}
</style>
