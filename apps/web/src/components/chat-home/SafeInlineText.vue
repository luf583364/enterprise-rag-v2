<script setup lang="ts">
import { computed } from "vue";

import { parseInlineMarkdown } from "@/utils/safeMarkdown";

const props = defineProps<{ text: string }>();
const tokens = computed(() => parseInlineMarkdown(props.text));
</script>

<template>
  <template v-for="(token, index) in tokens" :key="`${token.type}-${index}`">
    <strong v-if="token.type === 'strong'">{{ token.content }}</strong>
    <code v-else-if="token.type === 'code'">{{ token.content }}</code>
    <a v-else-if="token.type === 'link'" :href="token.href">{{ token.content }}</a>
    <template v-else>{{ token.content }}</template>
  </template>
</template>
