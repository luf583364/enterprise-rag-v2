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
    <SafeMath v-else-if="token.type === 'math'" :text="token.content" :source="token.source" :display="token.display" />
    <a v-else-if="token.type === 'link'" :href="token.href">{{ token.content }}</a>
    <template v-else>{{ token.content }}</template>
  </template>
</template>
