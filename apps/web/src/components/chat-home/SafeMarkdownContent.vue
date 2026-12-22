<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watchEffect } from "vue";

import DynamicResultTable from "@/components/DynamicResultTable.vue";
import SafeInlineText from "@/components/chat-home/SafeInlineText.vue";
import SafeMarkdownList from "@/components/chat-home/SafeMarkdownList.vue";
import { businessDisplayLabel } from "@/components/delivery/businessDisplay";
import { rememberRenderedMarkdown } from "@/utils/copyPlainText";
import { topicParagraphs, parseSafeMarkdown, type SafeMarkdownBlock } from "@/utils/safeMarkdown";

const props = withDefaults(defineProps<{ content: string; allowTables?: boolean; streaming?: boolean; topicLayout?: boolean; verifiedSource?: boolean }>(), { allowTables: true, streaming: false });
const root = ref<HTMLElement | null>(null);
watchEffect(() => {
  if (root.value) rememberRenderedMarkdown(root.value, props.content);
});
const blocks = computed(() => {
  const parsed = parseSafeMarkdown(props.content, props.streaming, props.verifiedSource);
  if (!props.topicLayout) return parsed;
  return parsed.flatMap<SafeMarkdownBlock>(block => block.type === "paragraph"
    ? topicParagraphs(block.text).map(text => ({ ...block, text })) : [block]);
});
const SafeMath = defineAsyncComponent(() => import("./SafeMath.vue"));
const SafeDiagram = defineAsyncComponent(() => import("./SafeDiagram.vue"));
</script>

<template>
  <div ref="root" class="safe-markdown" :class="{ 'topic-prose': topicLayout, 'is-streaming': streaming }">
    <template v-for="(block, index) in blocks" :key="`${block.type}-${index}`">
      <SafeMath v-if="block.type === 'math'" :text="block.text" :source="block.source" display />
      <SafeDiagram v-else-if="block.type === 'diagram'" :source="block.text" />
      <pre v-else-if="block.type === 'code'" class="safe-markdown__code"><code>{{ block.text }}</code></pre>
      <component :is="'h' + block.level" v-else-if="block.type === 'heading'">
        <SafeInlineText :text="block.text" />
      </component>
      <p v-else-if="block.type === 'paragraph'">
        <SafeInlineText :text="block.text" />
      </p>
      <blockquote v-else-if="block.type === 'blockquote'">
        <SafeInlineText :text="block.text" />
      </blockquote>
      <SafeMarkdownList v-else-if="block.type === 'list'" :block="block" />
      <div v-else-if="block.type === 'table' && allowTables && verifiedSource" class="verified-table">
        <table>
          <thead><tr><th v-for="(cell, i) in block.columns" :key="i" scope="col"><SafeInlineText :text="cell" /></th></tr></thead>
          <tbody><tr v-for="(row, i) in block.rows" :key="i"><td v-for="(cell, j) in row" :key="j"><SafeInlineText :text="cell" /></td></tr></tbody>
        </table>
      </div>
      <DynamicResultTable
        v-else-if="block.type === 'table' && allowTables"
        :layout="block.columns.length <= 3 ? 'document' : 'data'"
        :columns="block.columns.map((column) => businessDisplayLabel(column, '字段'))"
        :rows="block.rows"
      />
      <p v-else-if="block.type === 'table'">{{ [block.columns, ...block.rows].map((row) => row.join(' | ')).join('\n') }}</p>
      <hr v-else>
    </template>
  </div>
</template>

<style scoped>
.safe-markdown {
  /* The message container owns the reading width for prose, lists and formulas. */
  display: grid;
  width: 100%;
  min-width: 0;
  gap: 12px;
  color: var(--c-text);
  font-size: var(--text-chat);
  line-height: var(--leading-reading);
}

.safe-markdown h2,
.safe-markdown h3,
.safe-markdown p,
.safe-markdown blockquote,
.safe-markdown :deep(ol),
.safe-markdown :deep(ul) {
  margin: 0;
}

.safe-markdown h2 {
  margin-top: 20px;
  color: var(--c-text);
  font-size: 19px;
  font-weight: var(--weight-semibold);
  line-height: 1.45;
}

.safe-markdown h2:first-child {
  margin-top: 0;
}
.verified-table { overflow-x: auto; }
.verified-table table { width: 100%; border-collapse: collapse; }
.verified-table :is(th, td) { padding: .45em .7em; text-align: start; border-bottom: 1px solid var(--c-border); }

.safe-markdown h3 {
  margin-top: 12px;
  color: var(--c-text);
  font-size: var(--text-chat);
  line-height: 1.5;
  font-weight: var(--weight-semibold);
}

.safe-markdown h3:first-child { margin-top: 0; }

.safe-markdown p {
  color: var(--c-text);
  overflow-wrap: anywhere;
}

.safe-markdown :deep(strong) {
  color: var(--c-text);
  font-weight: var(--weight-semibold);
}

.safe-markdown :deep(code) {
  border: var(--border-width) solid var(--c-border);
  border-radius: 5px;
  background: var(--c-surface-2);
  padding: 1px 5px;
  color: var(--c-brand-deep);
  font: 0.88em/1.45 var(--font-mono);
}

.safe-markdown ol,
.safe-markdown ul {
  display: grid;
  gap: 8px;
  padding-left: 1.45rem;
}

.safe-markdown :deep(li) {
  padding-left: 2px;
  color: var(--c-text);
  overflow-wrap: anywhere;
}

.safe-markdown :deep(li::marker) {
  color: var(--c-brand-link);
  font-weight: var(--weight-semibold);
}

.safe-markdown :deep(li > ol),
.safe-markdown :deep(li > ul) { margin: .4em 0 .1em; gap: .35em; }

.safe-markdown blockquote {
  border-left: var(--border-width) solid var(--c-border-strong);
  padding: 2px 0 2px 10px;
  color: var(--c-text-sub);
  font-size: var(--text-label);
  line-height: var(--leading-ui);
}

.safe-markdown hr {
  width: 100%;
  margin: 2px 0;
  border: 0;
  border-top: var(--border-width) solid var(--c-border);
}

.safe-markdown__code { min-width: 0; max-width: 100%; margin: 0; padding: 12px; overflow: auto; background: var(--c-surface-2); border-radius: var(--r-md); }
.safe-markdown__code > code { border: 0; padding: 0; background: transparent; }

</style>
