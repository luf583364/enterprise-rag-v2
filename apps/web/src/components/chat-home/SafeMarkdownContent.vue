<script setup lang="ts">
import { computed, defineAsyncComponent } from "vue";

import DynamicResultTable from "@/components/DynamicResultTable.vue";
import SafeInlineText from "@/components/chat-home/SafeInlineText.vue";
import { businessDisplayLabel } from "@/components/delivery/businessDisplay";
import { topicParagraphs, parseSafeMarkdown, type SafeMarkdownBlock } from "@/utils/safeMarkdown";

const props = withDefaults(defineProps<{ content: string; allowTables?: boolean; streaming?: boolean; topicLayout?: boolean; readingLayout?: boolean }>(), { allowTables: true, streaming: false });
const blocks = computed(() => {
  const parsed = parseSafeMarkdown(props.content, props.streaming);
  if (!props.topicLayout) return parsed;
  return parsed.flatMap<SafeMarkdownBlock>(block => block.type === "paragraph"
    ? topicParagraphs(block.text).map(text => ({ ...block, text })) : [block]);
});
const SafeMath = defineAsyncComponent(() => import("./SafeMath.vue"));
const sectionBlocks = computed(() => blocks.value.map(block => {
  if (props.readingLayout && block.type === "list" && !block.ordered && block.items.length >= 4
      && block.items.length % 2 === 0 && block.items.every((item, i) => item.depth === i % 2)) {
    return { type: "pairs" as const, rows: block.items.filter((_, i) => i % 2 === 0)
      .map((item, i) => ({ label: item.text, body: block.items[i * 2 + 1].text })) };
  }
  return block;
}));
</script>

<template>
  <div class="safe-markdown" :class="{ 'topic-prose': topicLayout }">
    <template v-for="(block, index) in sectionBlocks" :key="`${block.type}-${index}`">
      <SafeMath v-if="block.type === 'math'" :text="block.text" :source="block.source" display />
      <pre v-else-if="block.type === 'code'" class="safe-markdown__code"><code>{{ block.text }}</code></pre>
      <h2 v-else-if="block.type === 'heading' && block.level === 2">
        <SafeInlineText :text="block.text" />
      </h2>
      <h3 v-else-if="block.type === 'heading'">
        <SafeInlineText :text="block.text" />
      </h3>
      <p v-else-if="block.type === 'paragraph'">
        <SafeInlineText :text="block.text" />
      </p>
      <blockquote v-else-if="block.type === 'blockquote'">
        <SafeInlineText :text="block.text" />
      </blockquote>
      <dl v-else-if="block.type === 'pairs'" class="reading-pairs">
        <div v-for="(row, i) in block.rows" :key="i">
          <dt><SafeInlineText :text="row.label" /></dt>
          <dd><SafeInlineText :text="row.body" /></dd>
        </div>
      </dl>
      <component :is="block.ordered ? 'ol' : 'ul'" v-else-if="block.type === 'list'">
        <li
          v-for="(item, itemIndex) in block.items"
          :key="itemIndex"
          :style="{ '--list-depth': item.depth }"
        >
          <SafeInlineText :text="item.text" />
        </li>
      </component>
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
.safe-markdown ol,
.safe-markdown ul {
  margin: 0;
}

.safe-markdown h2 {
  margin-top: 14px;
  color: var(--c-text);
  font-size: 19px;
  font-weight: var(--weight-semibold);
  line-height: 1.45;
}

.safe-markdown h2:first-child {
  margin-top: 0;
}
.reading-pairs { margin: 0; border-bottom: var(--border-width) solid var(--c-border); }
.reading-pairs > div { display: grid; gap: .25rem; border-top: var(--border-width) solid var(--c-border); padding: .68rem 0; }
.reading-pairs dt { color: var(--c-brand-deep); font-weight: var(--weight-semibold); }
.reading-pairs dd { margin: 0; }
@container (min-width: 680px) {
  .reading-pairs > div { grid-template-columns: minmax(10rem, 1fr) minmax(0, 4fr); gap: 1.25rem; }
}

.safe-markdown h3 {
  margin-top: 5px;
  color: var(--c-text);
  font-size: var(--text-chat);
  line-height: 1.5;
}

.safe-markdown p {
  color: var(--c-text);
  overflow-wrap: anywhere;
}

.safe-markdown :deep(strong) {
  color: var(--c-text);
  font-weight: inherit;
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

.safe-markdown li {
  padding-left: calc(var(--list-depth, 0) * 18px + 2px);
  color: var(--c-text);
  overflow-wrap: anywhere;
}

.safe-markdown li::marker {
  color: var(--c-brand-link);
  font-weight: var(--weight-semibold);
}

.safe-markdown blockquote {
  border-left: var(--border-width) solid var(--c-border-strong);
  border-radius: 0 var(--r-md) var(--r-md) 0;
  background: var(--c-copper-soft);
  padding: 10px 13px;
  color: var(--c-text-sub);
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
