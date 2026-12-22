<script setup lang="ts">
import { computed, defineAsyncComponent, inject } from "vue";

import { resolveInlineCitation } from "@/components/delivery/citationPresentation";
import { parseInlineMarkdown } from "@/utils/safeMarkdown";

const props = defineProps<{ text: string }>();
const resolveCitation = inject(resolveInlineCitation, null);
const tokens = computed(() => parseInlineMarkdown(props.text).map(token => token.type === "citation"
  ? { ...token, open: resolveCitation?.(Number(token.content.slice(1, -1))) }
  : token));
const SafeMath = defineAsyncComponent(() => import("./SafeMath.vue"));
</script>

<template>
  <template v-for="(token, index) in tokens" :key="`${token.type}-${index}`">
    <strong v-if="token.type === 'strong' && !parseInlineMarkdown(token.content).some(part => part.type === 'math' || part.type === 'citation')">{{ token.content }}</strong>
    <strong v-else-if="token.type === 'strong'"><SafeInlineText :text="token.content" /></strong>
    <code v-else-if="token.type === 'code'">{{ token.content }}</code>
    <sup v-else-if="token.type === 'citation' && token.open" class="citation-ref" :data-copy-value="'[' + token.content.slice(1, -1) + ']'">
      <button type="button" :aria-label="'查看引用 ' + token.content.slice(1, -1)" @click="token.open()">[{{ token.content.slice(1, -1) }}]</button>
    </sup>
    <sup v-else-if="token.type === 'citation'" class="citation-ref" :aria-label="'引用 ' + token.content.slice(1, -1)">[{{ token.content.slice(1, -1) }}]</sup>
    <SafeMath v-else-if="token.type === 'math'" :text="token.content" :source="token.source" :display="token.display" />
    <a v-else-if="token.type === 'link'" :href="token.href">{{ token.content }}</a>
    <template v-else>{{ token.content }}</template>
  </template>
</template>

<style>
.citation-ref button { padding: 2px; background: none; border: 0; color: var(--c-brand-link); font: inherit; line-height: 1; cursor: pointer; }
.citation-ref button:hover { text-decoration: underline; }
.citation-ref button:focus-visible { outline: var(--focus-outline); }
.citation-ref {
  margin-inline: .15em;
  color: var(--c-text-sub);
  font-size: .65em;
  font-weight: var(--weight-regular);
  line-height: 0;
  vertical-align: super;
  white-space: nowrap;
}
</style>
