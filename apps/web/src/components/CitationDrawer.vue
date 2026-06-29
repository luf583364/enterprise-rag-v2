<script setup lang="ts">
import type { CitationItem } from "@/types/events";

defineProps<{
  citations: CitationItem[];
}>();
</script>

<template>
  <aside class="drawer">
    <header class="drawer__header">
      <h2>引用</h2>
      <span>{{ citations.length }}</span>
    </header>
    <ol v-if="citations.length" class="citation-list">
      <li v-for="item in citations" :key="item.citation_id" class="citation">
        <strong>{{ item.file_name || item.file_id || item.source_type }}</strong>
        <span>{{ item.source_type }}</span>
        <span v-if="item.page">p.{{ item.page }}</span>
        <span v-if="item.table_id">table {{ item.table_id }}</span>
        <span v-if="item.source_span">{{ item.source_span }}</span>
        <span v-if="item.score !== null && item.score !== undefined">
          score {{ item.score.toFixed(4) }}
        </span>
        <p>{{ item.preview_text || item.citation_id }}</p>
      </li>
    </ol>
    <p v-else class="empty">暂无引用</p>
  </aside>
</template>

<style scoped>
.drawer {
  min-height: 0;
  border-left: 1px solid #d8dde6;
  background: #fbfcfd;
  padding: 1rem;
  overflow: auto;
}

.drawer__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 0.75rem;
}

h2 {
  margin: 0;
  font-size: 0.95rem;
}

.citation-list {
  display: grid;
  gap: 0.65rem;
  margin: 0;
  padding: 0;
  list-style: none;
}

.citation {
  border: 1px solid #d8dde6;
  border-radius: 8px;
  background: #ffffff;
  padding: 0.75rem;
}

.citation strong,
.citation span {
  display: block;
  color: #172033;
  font-size: 0.82rem;
}

.citation p,
.empty {
  margin: 0.45rem 0 0;
  color: #596579;
  font-size: 0.82rem;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
</style>
