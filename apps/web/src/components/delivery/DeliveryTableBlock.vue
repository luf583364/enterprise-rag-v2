<script setup lang="ts">
import { computed } from "vue";

import DynamicResultTable from "@/components/DynamicResultTable.vue";
import { businessDisplayLabel } from "./businessDisplay";
import type { AnswerBlockV1, DataTableBlockV1, DataTableCellV1 } from "@shared/answer-view-model";

const props = defineProps<{ block: AnswerBlockV1; documentMode?: boolean; findingStart?: number }>();
const tableBlock = computed(() =>
  props.block.kind === "data_table" ? (props.block as DataTableBlockV1) : null,
);
const columns = computed(
  () =>
    tableBlock.value?.columns.map((column) => businessDisplayLabel(column.label, "统计字段")) ?? [],
);
const rows = computed(() => {
  if (!tableBlock.value) return [];
  return tableBlock.value.rows.map((row) =>
    tableBlock.value!.columns.map((column) => {
      const cell = row.cells.find((candidate) => candidate.column_id === column.column_id);
      return displayCell(cell);
    }),
  );
});

function displayCell(cell?: DataTableCellV1): string {
  if (!cell || cell.status === "missing") return "—";
  if (cell.status === "masked") return "已脱敏";
  const value = cell.formatted_value ?? cell.value;
  const suffix = cell.status === "conflicted" ? "（存在冲突）" : "";
  return `${value === null || value === "" ? "—" : String(value)}${suffix}`;
}
</script>

<template>
  <section v-if="tableBlock" class="table-block" :class="{ 'is-document-table': documentMode && columns.length <= 3 }" :aria-labelledby="`${block.block_id}-title`">
    <h2 v-if="documentMode && findingStart === 1" class="document-core-title">核心发现</h2>
    <h3 v-if="documentMode" :id="`${block.block_id}-title`" class="document-table-title">
      {{ findingStart }}. {{ businessDisplayLabel(block.label, "数据表格") }}
    </h3>
    <h2 v-else :id="`${block.block_id}-title`" class="sr-only">
      {{ businessDisplayLabel(block.label, "数据表格") }}
    </h2>
    <DynamicResultTable
      :title="documentMode ? '表格结果' : businessDisplayLabel(block.label, '数据表格')"
      :columns="columns"
      :rows="rows"
      :progressive="tableBlock.preview_row_count > 20"
      :row-batch-size="4"
    />
    <p v-if="tableBlock.row_count > tableBlock.rows.length" class="table-note">
      当前展示 {{ tableBlock.rows.length }} /
      {{ tableBlock.row_count }} 行，完整结果请通过受治理制品查看。
    </p>
  </section>
</template>

<style scoped>
.table-block {
  min-width: 0;
}
.is-document-table :deep(table) {
  width: 100%;
  min-width: 0;
  table-layout: fixed;
}
.is-document-table :deep(th),
.is-document-table :deep(td) {
  min-width: 0;
  max-width: none;
}
.is-document-table :deep(th:first-child) {
  width: 20%;
}
.document-table-title {
  margin: 0 0 12px;
  color: var(--c-text);
  font-size: 15px;
  font-weight: 700;
}
.document-core-title {
  margin: 0 0 16px;
  padding-left: 12px;
  border-left: 3px solid var(--c-brand);
  font-size: 18px;
}

.table-note {
  margin: 8px 2px 0;
  color: var(--c-text-muted);
  font-size: 12px;
}
</style>
