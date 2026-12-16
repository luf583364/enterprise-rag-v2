<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Copy, Maximize2, X } from "@lucide/vue";
import { copyPlainText } from "@/utils/copyPlainText";

const props = withDefaults(defineProps<{
  title?: string | null;
  columns: string[];
  rows: unknown[][];
  progressive?: boolean;
  rowBatchSize?: number;
  layout?: "data" | "document";
  expandable?: boolean;
}>(), {
  title: null,
  progressive: false,
  rowBatchSize: 4,
  layout: "data",
  expandable: true,
});

const scrollElement = ref<HTMLElement | null>(null);
const overflowing = ref(false);
const atLastColumn = ref(false);
const copyNotice = ref("");
const tableDialog = ref<HTMLDialogElement | null>(null);
const expanded = ref(false);
defineSlots<{
  cellSuffix?(props: { rowIndex: number; columnIndex: number; closeExpanded?: () => void }): unknown;
}>();
function closeExpanded(): void {
  tableDialog.value?.close();
}
let resizeObserver: ResizeObserver | undefined;
function updateOverflow(): void {
  const element = scrollElement.value;
  if (!element) return;
  overflowing.value = element.scrollWidth - element.clientWidth > 1;
  atLastColumn.value = element.scrollLeft >= element.scrollWidth - element.clientWidth - 1;
}
onMounted(() => {
  updateOverflow();
  if (typeof ResizeObserver !== "undefined" && scrollElement.value) {
    resizeObserver = new ResizeObserver(updateOverflow);
    resizeObserver.observe(scrollElement.value);
    const table = scrollElement.value.querySelector("table");
    if (table) resizeObserver.observe(table);
  }
});
onBeforeUnmount(() => resizeObserver?.disconnect());

function nextColumns(): void {
  const element = scrollElement.value;
  if (!element) return;
  element.scrollTo({ left: atLastColumn.value ? 0 : element.scrollLeft + Math.max(1, element.clientWidth - 32), behavior: "auto" });
  updateOverflow();
}
async function expandTable(): Promise<void> {
  expanded.value = true;
  await nextTick();
  tableDialog.value?.showModal();
}
async function copyTable(): Promise<void> {
  const field = (value: unknown) => `"${cellText(value).replaceAll('"', '""')}"`;
  const text = [props.columns, ...props.rows.map(row => props.columns.map((_, index) => row[index]))]
    .map(row => row.map(field).join("\t")).join("\n");
  copyNotice.value = await copyPlainText(text) ? "表格已复制" : "复制失败，请重试";
}
const numericColumns = computed(() => props.columns.map((_, index) => {
  let found = false;
  for (const row of props.rows) {
    const value = row[index];
    if (value == null || value === "" || value === "-" || value === "—") continue;
    if (typeof value !== "number" && !(typeof value === "string" && /^[-+]?\d[\d,]*(?:\.\d+)?%?$/.test(value))) return false;
    found = true;
  }
  return found;
}));

const visibleRowCount = ref(props.progressive ? 0 : props.rows.length);
let revealTimer: ReturnType<typeof setTimeout> | null = null;
const visibleRows = computed(() => props.rows.slice(0, visibleRowCount.value));
const isRevealing = computed(
  () => props.progressive && visibleRowCount.value < props.rows.length,
);

watch(
  () => [props.rows, props.progressive, props.rowBatchSize] as const,
  () => { copyNotice.value = ""; startReveal(); },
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
    <header class="result-table__head">
      <strong v-if="layout !== 'document'">{{ props.title || '数据明细' }}</strong>
      <div class="result-table__actions" data-copy-omit>
        <span v-if="layout !== 'document'">{{ isRevealing ? `${visibleRowCount}/${props.rows.length}` : props.rows.length }} 行</span>
        <button v-if="expandable" type="button" aria-label="展开表格" @click="expandTable"><Maximize2 :size="14" aria-hidden="true" /><span>展开</span></button>
        <button type="button" aria-label="复制表格" :title="copyNotice || '复制表格'" :disabled="isRevealing || !props.rows.length" @click="copyTable"><Copy :size="14" aria-hidden="true" /><span>{{ copyNotice ? (copyNotice === '表格已复制' ? '已复制' : '重试复制') : '复制' }}</span></button>
      </div>
    </header>
    <div
      ref="scrollElement"
      class="result-table__scroll"
      tabindex="0"
      aria-label="表格内容，可横向滚动查看所有列"
      @scroll="updateOverflow"
    >
      <table>
        <caption class="sr-only" data-copy-omit>{{ props.title || '表格数据' }}</caption>
        <colgroup v-if="layout === 'document' && columns.length === 2">
          <col class="result-table__subject-column">
          <col>
        </colgroup>
        <thead>
          <tr>
            <th
              v-for="(column, columnIndex) in props.columns"
              :key="`${columnIndex}-${column}`"
              :title="column"
              :class="{ 'is-numeric': numericColumns[columnIndex] }"
              scope="col"
            >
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
              :class="{ 'is-numeric': numericColumns[columnIndex] }"
            >
              {{ cellText(row[columnIndex]) }}<span v-if="$slots.cellSuffix" class="cell-suffix"><slot name="cellSuffix" :row-index="rowIndex" :column-index="columnIndex" /></span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="overflowing" class="result-table__navigation" data-copy-omit>
      <span>左右滑动查看完整表格</span>
      <button type="button" @click="nextColumns">{{ atLastColumn ? '返回首列' : '查看后续列' }}</button>
    </div>
    <p class="sr-only" role="status" aria-live="polite">{{ copyNotice }}</p>
    <Teleport to="body">
      <dialog v-if="expanded" ref="tableDialog" class="result-table-dialog" :aria-label="props.title || '表格详情'" @close="expanded = false">
        <header><strong>{{ props.title || '表格详情' }}</strong><button type="button" aria-label="关闭表格" @click="tableDialog?.close()"><X :size="18" aria-hidden="true" /></button></header>
        <DynamicResultTable :title="props.title" :columns="props.columns" :rows="props.rows" :layout="layout" :expandable="false">
          <template v-if="$slots.cellSuffix" #cellSuffix="cell">
            <slot name="cellSuffix" v-bind="cell" :close-expanded="closeExpanded" />
          </template>
        </DynamicResultTable>
      </dialog>
    </Teleport>
  </section>
</template>

<style scoped>
.result-table {
  width: 100%;
  min-width: 0;
  margin-top: 0.85rem;
  border: var(--border-width) solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface-soft);
  overflow: hidden;
}

.result-table__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  border-bottom: var(--border-width) solid var(--c-border);
  background: var(--c-surface-soft);
  padding: 10px 12px;
}

.result-table__head strong {
  min-width: 0;
  color: var(--c-text);
  font-size: var(--text-label);
  font-weight: var(--weight-bold);
  line-height: 1.5;
  overflow-wrap: anywhere;
  white-space: normal;
}

.result-table__head span {
  flex: none;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
  font-weight: var(--weight-regular);
}
.result-table__actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 10px; margin-left: auto; transition: opacity var(--motion-fast) ease; }
.result-table__actions button, .result-table__navigation button, .result-table-dialog > header button { display: inline-flex; align-items: center; justify-content: center; gap: 5px; min-height: 28px; border: 0; border-radius: 5px; padding: 3px 5px; background: transparent; color: var(--c-text-sub); font: inherit; font-size: var(--text-caption); cursor: pointer; }
.result-table__actions button:hover:not(:disabled), .result-table__navigation button:hover { background: var(--c-brand-soft); color: var(--c-brand-link); }
.result-table__actions button:disabled { opacity: .45; cursor: default; }
.result-table__actions button:focus-visible, .result-table__navigation button:focus-visible, .result-table-dialog > header button:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
.result-table__navigation { display: flex; align-items: center; justify-content: space-between; gap: 8px; border-top: var(--border-width) solid var(--c-border); padding: 6px 10px; font-size: var(--text-caption); color: var(--c-text-sub); }
.result-table-dialog { width: min(1400px, calc(100vw - 32px)); max-width: none; max-height: calc(100dvh - 48px); overflow: auto; border: var(--border-width) solid var(--c-border); border-radius: 12px; padding: 20px; background: var(--c-surface-soft); color: var(--c-text); }
.result-table-dialog::backdrop { background: rgba(0, 0, 0, .32); }
.result-table-dialog > header { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.result-table-dialog > header button { min-width: 36px; min-height: 36px; }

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
  border-top: var(--border-width) solid var(--c-border);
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
  font-size: var(--text-label);
}

th,
td {
  min-width: 112px;
  max-width: 360px;
  border-bottom: var(--border-width) solid var(--c-border);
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
  font-weight: var(--weight-bold);
  line-height: 1.45;
  white-space: normal;
}

td {
  color: var(--c-text);
  line-height: 1.55;
  white-space: pre-wrap;
}
.is-numeric { text-align: right; font-variant-numeric: tabular-nums; }
.is-numeric .cell-suffix:not(:empty) { display: block; line-height: 1; }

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

.result-table--document .result-table__head {
  padding: 4px 8px;
  border-bottom: 0;
  background: transparent;
}

.result-table--document table {
  width: 100%;
  min-width: 520px;
  table-layout: fixed;
  font-size: var(--text-body);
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

.result-table--document td + td,
.result-table--document th + th {
  border-left: var(--border-width) solid var(--c-border);
}

.result-table--document tbody tr:nth-child(even) {
  background: color-mix(in srgb, var(--c-surface-2) 35%, var(--c-surface-soft));
}

@media (hover: hover) and (pointer: fine) {
  .result-table__actions { opacity: 0; pointer-events: none; }
  .result-table:hover > .result-table__head > .result-table__actions,
  .result-table:has(:focus-visible) > .result-table__head > .result-table__actions { opacity: 1; pointer-events: auto; }
}

</style>
