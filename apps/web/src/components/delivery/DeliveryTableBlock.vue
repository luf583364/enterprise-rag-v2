<script setup lang="ts">
import { computed } from "vue";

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
const title = computed(() => knowledgeTable.value ? props.block.label || "数据表格" : businessDisplayLabel(props.block.label, "数据表格"));
const columns = computed(() => tableBlock.value?.columns.map(column =>
  knowledgeTable.value ? column.label : businessDisplayLabel(column.label, "统计字段")) ?? []);
const orderedCells = computed(() => {
  const table = tableBlock.value;
  return table?.rows.map(row => table.columns.map(column =>
    row.cells.find(cell => cell.column_id === column.column_id))) ?? [];
});
const rows = computed(() => orderedCells.value.map(row => row.map(displayCell)));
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

function displayCell(cell?: DataTableCellV1): string {
  if (!cell || cell.status === "missing") return "—";
  if (cell.status === "masked") return "已脱敏";
  const value = cell.formatted_value ?? cell.value;
  const suffix = cell.status === "conflicted" ? "（存在冲突）" : "";
  const text = knowledgeTable.value ? String(value) : businessDisplayValue(String(value), cell.column_id);
  return `${value === null || value === "" ? "—" : text}${suffix}`;
}
</script>

<template>
  <section v-if="tableBlock" class="table-block" :aria-labelledby="`${block.block_id}-title`">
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
      :rows="rows"
      :progressive="!reportMode && tableBlock.preview_row_count > 20"
      :row-batch-size="4"
    >
      <template v-if="knowledgeTable" #cellSuffix="{ rowIndex, columnIndex, closeExpanded }">
        <sup v-for="{ citation, number } in references[rowIndex][columnIndex]" :key="citation.citation_id"
          class="cell-reference" :data-copy-value="`[${number}]`">
          <button type="button" :aria-label="`查看引用 ${number}，${citationSourceTitle(citation)}`"
            @click="closeExpanded?.(); emit('openSource', citation)">[{{ number }}]</button>
        </sup>
      </template>
    </DynamicResultTable>
    <p v-if="!receiving && tableBlock.row_count > tableBlock.rows.length" class="table-note">
      当前展示 {{ tableBlock.rows.length }} /
      {{ tableBlock.row_count }} 行，完整结果请通过受治理制品查看。
    </p>
  </section>
</template>

<style scoped>
.table-block {
  min-width: 0;
}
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
