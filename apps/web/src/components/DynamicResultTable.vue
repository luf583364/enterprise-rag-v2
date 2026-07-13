<script setup lang="ts">
const props = withDefaults(defineProps<{
  title?: string | null;
  columns: string[];
  rows: unknown[][];
}>(), {
  title: null,
});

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
  <section class="result-table" aria-label="结构化查询结果">
    <header v-if="props.title" class="result-table__head">
      <strong>{{ props.title }}</strong>
      <span>{{ props.rows.length }} 行</span>
    </header>
    <div class="result-table__scroll">
      <table>
        <thead>
          <tr>
            <th v-for="column in props.columns" :key="column" :title="column">
              {{ column }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="props.rows.length === 0">
            <td :colspan="Math.max(props.columns.length, 1)" class="empty-cell">暂无结构化数据</td>
          </tr>
          <tr v-for="(row, rowIndex) in props.rows" v-else :key="rowIndex">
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
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-bottom: 1px solid rgba(31, 35, 32, 0.08);
  background: #f7f5ef;
  padding: 10px 12px;
}

.result-table__head strong {
  min-width: 0;
  overflow: hidden;
  color: #242621;
  font-size: 13px;
  font-weight: 800;
  text-overflow: ellipsis;
  white-space: nowrap;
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
}

table {
  width: 100%;
  min-width: max-content;
  border-collapse: collapse;
  font-size: 13px;
}

th,
td {
  max-width: 260px;
  border-bottom: 1px solid rgba(31, 35, 32, 0.08);
  padding: 9px 11px;
  text-align: left;
  vertical-align: top;
}

th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: #f4f2eb;
  color: #555951;
  font-weight: 800;
  white-space: nowrap;
}

td {
  color: #2a2c27;
  line-height: 1.55;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

tbody tr:hover td {
  background: #f8fbf8;
}

tbody tr:last-child td {
  border-bottom: 0;
}

.empty-cell {
  color: #8a887e;
  text-align: center;
}

@media (max-width: 720px) {
  th,
  td {
    max-width: 190px;
    padding: 8px 9px;
    font-size: 12px;
  }
}
</style>
