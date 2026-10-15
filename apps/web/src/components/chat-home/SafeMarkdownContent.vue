<script setup lang="ts">
import { computed } from "vue";

import DynamicResultTable from "@/components/DynamicResultTable.vue";
import SafeInlineText from "@/components/chat-home/SafeInlineText.vue";
import { businessDisplayLabel } from "@/components/delivery/businessDisplay";
import { parseSafeMarkdown } from "@/utils/safeMarkdown";

const props = withDefaults(defineProps<{ content: string; allowTables?: boolean }>(), { allowTables: true });
const blocks = computed(() => parseSafeMarkdown(props.content));
</script>

<template>
  <div class="safe-markdown">
    <template v-for="(block, index) in blocks" :key="`${block.type}-${index}`">
      <h2 v-if="block.type === 'heading' && block.level === 2">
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
  display: grid;
  width: 100%;
  min-width: 0;
  gap: 12px;
  color: var(--c-text);
  font-size: 15px;
  line-height: 1.78;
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
  margin-top: 11px;
  border-bottom: 1px solid var(--c-border);
  padding: 0 0 8px 12px;
  color: var(--c-text);
  font-size: 18px;
  line-height: 1.45;
  position: relative;
}

.safe-markdown h2::before {
  position: absolute;
  top: 0.18em;
  bottom: 0.55em;
  left: 0;
  width: 3px;
  border-radius: var(--r-pill);
  background: var(--c-brand);
  content: "";
}

.safe-markdown h2:first-child {
  margin-top: 0;
}

.safe-markdown h3 {
  margin-top: 5px;
  color: var(--c-text);
  font-size: 16px;
  line-height: 1.5;
}

.safe-markdown p {
  color: var(--c-text);
  overflow-wrap: anywhere;
}

.safe-markdown :deep(strong) {
  color: var(--c-text);
  font-weight: 760;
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
  font-weight: 750;
}

.safe-markdown blockquote {
  border-left: 3px solid var(--c-copper);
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

@media (max-width: 720px) {
  .safe-markdown {
    font-size: 14px;
    line-height: 1.72;
  }

  .safe-markdown h2 {
    font-size: 17px;
  }
}
</style>
