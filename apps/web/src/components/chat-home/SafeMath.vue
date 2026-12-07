<script setup lang="ts">
import { computed } from "vue";
import katex from "katex";
import "katex/dist/katex.min.css";

const props = defineProps<{ text: string; source: string; display?: boolean }>();
const html = computed(() => {
  if (props.text.length > 12000) return null;
  try {
    // MathJax package declarations don't change the expression; never load packages from model output.
    const tex = props.text.replace(/\\require\s*\{[a-zA-Z0-9_, -]+\}/g, "");
    return katex.renderToString(tex, {
      displayMode: props.display, output: "htmlAndMathml", throwOnError: true,
      trust: false, strict: "error", maxExpand: 1000, maxSize: 10,
      macros: {},
    });
  } catch {
    return null;
  }
});
</script>

<template>
  <span
    class="math-expression"
    :class="{ 'math-expression--display': display, 'math-expression--fallback': html === null }"
    :data-copy-value="source"
    :tabindex="display ? 0 : undefined"
    :role="display ? 'region' : undefined"
    :aria-label="display ? '公式，可横向滚动查看完整内容' : undefined"
  >
    <!-- Only KaTeX output reaches v-html; Markdown and fallback source remain escaped Vue text. -->
    <span v-if="html !== null" v-html="html" />
    <template v-else><span class="math-expression__notice">公式暂无法排版，已保留原文：</span>{{ source }}</template>
  </span>
</template>

<style scoped>
.math-expression { display: inline-block; max-width: 100%; overflow-x: auto; overflow-y: hidden; vertical-align: middle; padding: 4px 0; }
.math-expression :deep(.katex) { font-size: 1.08em; }
.math-expression--display { display: block; min-width: 0; margin: 6px 0; padding: 16px; border-radius: var(--r-md); background: var(--c-surface-2); }
.math-expression--display :deep(.katex-display) { margin: 0; }
.math-expression--display :deep(.katex-display > .katex) { width: max-content; min-width: 100%; }
.math-expression--fallback { white-space: pre-wrap; overflow-wrap: anywhere; }
.math-expression__notice { color: var(--c-text-sub); font-size: var(--text-caption); }
.math-expression:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
</style>
