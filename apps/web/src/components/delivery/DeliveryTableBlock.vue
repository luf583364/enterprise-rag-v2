<script setup lang="ts">
import { computed, inject, ref } from "vue";
import { chartColumns } from "./useChartMetrics";

import DynamicResultTable from "@/components/DynamicResultTable.vue";
import { citationSourceTitle, type SourceCitation } from "@/utils/citationSources";
import { businessDisplayLabel, businessDisplayValue } from "./businessDisplay";
import type { AnswerBlockV1, DataTableBlockV1, DataTableCellV1 } from "@shared/answer-view-model";

const props = defineProps<{ block: AnswerBlockV1; citations?: SourceCitation[]; documentMode?: boolean; findingStart?: number; reportMode?: boolean; receiving?: boolean }>();
const emit = defineEmits<{ openSource: [citation: SourceCitation] }>();
const tableBlock = computed(() =>
  props.block.kind === "data_table" ? (props.block as DataTableBlockV1) : null,
);
const knowledgeTable = computed(() => props.block.block_id.startsWith("goal-table-"));
const title = computed(() => knowledgeTable.value
  ? props.block.label || "数据表格"
  : businessDisplayLabel(props.block.label, "数据表格", props.block.kind));
const selectedColumns = inject(chartColumns, null);
const displayedColumns = computed(() => {
  const table = tableBlock.value;
  const all = table?.columns ?? [];
  const active = table?.visibility === "details" && selectedColumns?.get(table.block_id);
  if (!active || ![...active.keys()].every(label => all.some(column => column.label === label))) return all;
  return all.filter(column => active.get(column.label) !== false);
});
const columns = computed(() => displayedColumns.value.map(column =>
  knowledgeTable.value ? column.label : businessDisplayLabel(column.label, "统计字段")
    + (column.unit === "UNCONFIRMED" ? "（单位待确认）" : "")));
const orderedCells = computed(() => {
  const table = tableBlock.value;
  return table?.rows.map(row => displayedColumns.value.map(column =>
    row.cells.find(cell => cell.column_id === column.column_id))) ?? [];
});
const rows = computed(() => orderedCells.value.map(row => row.map((cell, index) => displayCell(cell, displayedColumns.value[index].unit))));
const filter = ref("");
const visibleIndexes = computed(() => {
  const query = filter.value.trim().toLocaleLowerCase();
  return rows.value.flatMap((row, index) =>
    !query || row.some(value => value.toLocaleLowerCase().includes(query)) ? [index] : []);
});
const visibleRows = computed(() => visibleIndexes.value.map(index => rows.value[index]));
const references = computed(() => {
  if (!knowledgeTable.value) return [];
  const catalog = (props.citations ?? []).map((citation, index) => ({ citation, number: index + 1 }))
    .filter(({ citation }) => props.block.citation_ids.includes(citation.citation_id));
  return orderedCells.value.map(row => {
    const perCell = row.map(cell => cell && cell.status !== "masked" && cell.status !== "missing"
      ? catalog.filter(({ citation }) => cell.citation_ids.includes(citation.citation_id)) : []);
    const first = perCell[0];
    if (first?.length && perCell.every(refs => refs.length === first.length && refs.every((ref, index) => ref === first[index]))) {
      return perCell.map((refs, index) => index === row.length - 1 ? refs : []);
    }
    return perCell;
  });
});

function displayCell(cell: DataTableCellV1 | undefined, unit?: string | null): string {
  if (!cell || cell.status === "missing") return "—";
  if (cell.status === "masked") return "已脱敏";
  const value = cell.formatted_value ?? cell.value;
  const suffix = cell.status === "conflicted" ? "（存在冲突）" : "";
  const text = knowledgeTable.value ? String(value) : businessDisplayValue(String(value), cell.column_id, unit);
  return `${value === null || value === "" ? "—" : text}${suffix}`;
}
</script>

<template>
  <section v-if="tableBlock" class="table-block" :aria-labelledby="`${block.block_id}-title`"
    :data-copy-cell-sources="knowledgeTable ? '' : undefined">
    <h2 v-if="documentMode && findingStart === 1" class="document-core-title">核心发现</h2>
    <h3 v-if="documentMode" :id="`${block.block_id}-title`" class="document-table-title">
      {{ findingStart }}. {{ title }}
    </h3>
    <h2 v-else :id="`${block.block_id}-title`" class="sr-only" data-copy-omit>
      {{ title }}
    </h2>
    <DynamicResultTable
      :title="title"
      :layout="documentMode && columns.length <= 3 ? 'document' : 'data'"
      :columns="columns"
      :rows="visibleRows"
      :progressive="!reportMode && tableBlock.preview_row_count > 20"
      :row-batch-size="4"
    >
      <template v-if="knowledgeTable && !receiving && rows.length > 1" #filter>
        <input v-model="filter" type="search" class="table-filter" aria-label="筛选表格" placeholder="筛选表格" data-copy-omit />
      </template>
      <template v-if="knowledgeTable" #cellSuffix="{ rowIndex, columnIndex, closeExpanded }">
        <sup v-for="{ citation, number } in references[visibleIndexes[rowIndex]][columnIndex]" :key="citation.citation_id"
          class="cell-reference" :data-copy-citation="citation.citation_id" :data-copy-value="`[${number}]`">
          <button type="button" :aria-label="`查看引用 ${number}，${citationSourceTitle(citation)}`"
            @click="closeExpanded?.(); emit('openSource', citation)">[{{ number }}]</button>
        </sup>
      </template>
    </DynamicResultTable>
    <p v-if="!receiving && tableBlock.row_count > tableBlock.rows.length" class="table-note">
      当前展示 {{ tableBlock.rows.length }} /
      {{ tableBlock.row_count }} 行
    </p>
  </section>
</template>

<style scoped>
.table-block {
  min-width: 0;
}
.table-filter {
  min-width: 0;
  width: min(12em, 36%);
  margin-inline-start: auto;
  padding: 5px 9px;
  color: var(--c-text);
  background: var(--c-surface);
  border: 1px solid var(--c-border);
  border-radius: var(--r-sm);
  font: inherit;
}
.table-filter:focus-visible { outline: var(--focus-outline); }
.cell-reference { margin-inline-start: .15em; font-size: .7em; line-height: 0; }
.cell-reference button { padding: .1em .2em; border: 0; background: transparent; color: var(--c-brand-link); font: inherit; line-height: 1.2; cursor: pointer; }
.cell-reference button:hover { text-decoration: underline; }
.cell-reference button:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
.document-table-title {
  margin: 0 0 12px;
  color: var(--c-text);
  font-size: 15px;
  font-weight: var(--weight-bold);
}
.document-core-title {
  margin: 0 0 16px;
  padding-bottom: 10px;
  border-bottom: var(--border-width) solid var(--c-border);
  font-size: var(--text-chat);
}

.table-note {
  margin: 8px 2px 0;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}
</style>
