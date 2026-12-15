<script setup lang="ts">
import { computed, defineAsyncComponent } from "vue";

import { parseInlineMarkdown } from "@/utils/safeMarkdown";

const props = defineProps<{ text: string }>();
const tokens = computed(() => parseInlineMarkdown(props.text));
const SafeMath = defineAsyncComponent(() => import("./SafeMath.vue"));
</script>

<template>
  <template v-for="(token, index) in tokens" :key="`${token.type}-${index}`">
    <strong v-if="token.type === 'strong' && !parseInlineMarkdown(token.content).some(part => part.type === 'math')">{{ token.content }}</strong>
    <strong v-else-if="token.type === 'strong'"><SafeInlineText :text="token.content" /></strong>
    <code v-else-if="token.type === 'code'">{{ token.content }}</code>
    <sup v-else-if="token.type === 'citation'" class="citation-ref" :aria-label="`引用 ${token.content.slice(1, -1)}`">[{{ token.content.slice(1, -1) }}]</sup>
    <SafeMath v-else-if="token.type === 'math'" :text="token.content" :source="token.source" :display="token.display" />
    <a v-else-if="token.type === 'link'" :href="token.href">{{ token.content }}</a>
    <template v-else>{{ token.content }}</template>
  </template>
</template>

<style>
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
