<script setup lang="ts">
import SafeInlineText from "./SafeInlineText.vue";
import type { MarkdownListBlock } from "@/utils/safeMarkdown";

defineProps<{ block: MarkdownListBlock }>();
</script>

<template>
  <component :is="block.ordered ? 'ol' : 'ul'" :start="block.start">
    <li v-for="(item, index) in block.items" :key="index">
      <SafeInlineText :text="item.text" />
      <SafeMarkdownList v-for="(child, childIndex) in item.children" :key="childIndex" :block="child" />
    </li>
  </component>
</template>
