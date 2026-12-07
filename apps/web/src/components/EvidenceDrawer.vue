<script setup lang="ts">
import type { CitationItem, WireCitation } from "@/types/events";
import { citationPreview } from "@/utils/citationSources";

defineProps<{
  citations: WireCitation[];
}>();

const FIELD_ORDER: Array<keyof CitationItem> = [
  "source_type",
  "file_name",
  "file_id",
  "page",
  "table_id",
  "source_span",
  "score",
];

function citationField(item: WireCitation, field: keyof CitationItem): unknown {
  return field in item ? Reflect.get(item, field) : null;
}
</script>

<template>
  <aside class="evidence-drawer">
    <header class="evidence-drawer__header">
      <h2>Evidence</h2>
      <span>{{ citations.length }}</span>
    </header>

    <ol v-if="citations.length" class="evidence-list">
      <li v-for="item in citations" :key="item.citation_id" class="evidence">
        <strong>{{ item.citation_id }}</strong>
        <dl>
          <template v-for="field in FIELD_ORDER" :key="field">
            <div v-if="citationField(item, field) !== null && citationField(item, field) !== undefined && citationField(item, field) !== ''">
              <dt>{{ field }}</dt>
              <dd>{{ citationField(item, field) }}</dd>
            </div>
          </template>
        </dl>
        <p>{{ citationPreview(item) || "-" }}</p>
      </li>
    </ol>
    <p v-else class="empty">No evidence for the latest answer.</p>
  </aside>
</template>

<style scoped>
.evidence-drawer {
  min-height: 0;
  border-left: var(--border-width) solid var(--c-border);
  background: var(--c-surface-soft);
  padding: 1rem;
  overflow: auto;
}

.evidence-drawer__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 0.75rem;
}

h2 {
  margin: 0;
  font-size: 0.95rem;
}

.evidence-list {
  display: grid;
  gap: 0.65rem;
  margin: 0;
  padding: 0;
  list-style: none;
}

.evidence {
  border: var(--border-width) solid var(--c-border);
  border-radius: 8px;
  background: var(--c-surface);
  padding: 0.75rem;
}

.evidence strong {
  display: block;
  margin-bottom: 0.45rem;
  color: var(--c-text);
  font-size: 0.82rem;
  overflow-wrap: anywhere;
}

dl {
  display: grid;
  gap: 0.35rem;
  margin: 0;
}

dl div {
  display: grid;
  grid-template-columns: 6.5rem minmax(0, 1fr);
  gap: 0.5rem;
}

dt,
dd,
.evidence p,
.empty {
  margin: 0;
  font-size: 0.82rem;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

dt {
  color: var(--c-text-sub);
}

dd,
.evidence p {
  color: var(--c-text);
}

.evidence p,
.empty {
  margin-top: 0.55rem;
  color: var(--c-text-sub);
}
</style>
