<script setup lang="ts">
import { computed, defineAsyncComponent } from "vue";

import DynamicResultTable from "@/components/DynamicResultTable.vue";
import SafeInlineText from "@/components/chat-home/SafeInlineText.vue";
import { businessDisplayLabel } from "@/components/delivery/businessDisplay";
import { parseSafeMarkdown } from "@/utils/safeMarkdown";

const props = withDefaults(defineProps<{ content: string; allowTables?: boolean; streaming?: boolean }>(), { allowTables: true, streaming: false });
const blocks = computed(() => parseSafeMarkdown(props.content, props.streaming));
const SafeMath = defineAsyncComponent(() => import("./SafeMath.vue"));
</script>

<template>
  <div class="safe-markdown">
    <template v-for="(block, index) in blocks" :key="`${block.type}-${index}`">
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
  font-weight: var(--weight-semibold);
}

.safe-markdown :deep(code) {
  border: 1px solid var(--c-border);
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
  color: var(--c-brand);
  font-weight: var(--weight-semibold);
}

.safe-markdown blockquote {
  border-left: 1px solid var(--c-border-strong);
  border-radius: 0 var(--r-md) var(--r-md) 0;
  background: var(--c-copper-soft);
  padding: 10px 13px;
  color: var(--c-text-sub);
}

.safe-markdown hr {
  width: 100%;
  margin: 2px 0;
  border: 0;
  border-top: 1px solid var(--c-border);
}

.safe-markdown__code { min-width: 0; max-width: 100%; margin: 0; padding: 12px; overflow: auto; background: var(--c-surface-2); border-radius: var(--r-md); }
.safe-markdown__code > code { border: 0; padding: 0; background: transparent; }

@media (max-width: 720px) {
  .safe-markdown {
    font-size: var(--text-chat);
    line-height: var(--leading-reading);
  }

  .safe-markdown h2 {
    font-size: 17px;
  }
}
</style>
