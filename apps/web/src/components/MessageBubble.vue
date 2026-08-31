<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from "vue";

import CitationBadges from "@/components/CitationBadges.vue";
import DynamicResultTable from "@/components/DynamicResultTable.vue";
import AnswerViewRenderer from "@/components/delivery/AnswerViewRenderer.vue";
import type { ChatMessage } from "@/stores/chat";
import type { CitationItem } from "@/types/events";

const BusinessMessageRenderer = defineAsyncComponent(
  () => import("@/components/business/BusinessMessageRenderer.vue"),
);

const props = defineProps<{
  message: ChatMessage;
}>();

const emit = defineEmits<{
  openCitationSource: [payload: { citation: CitationItem; message: ChatMessage }];
  previewCitationSource: [payload: { citation: CitationItem | null; message: ChatMessage }];
  openProcessing: [message: ChatMessage];
  businessPrompt: [message: string];
}>();

const elapsedMs = ref(0);
let thinkingStartedAt = Date.now();
let timer: ReturnType<typeof setInterval> | null = null;

const isThinking = computed(
  () =>
    props.message.role === "assistant" &&
    props.message.status === "streaming" &&
    !hasRenderableContent.value &&
    !props.message.table &&
    !props.message.answerView,
);
const thinkingSeconds = computed(() => Math.max(0, elapsedMs.value / 1000).toFixed(1));
const contentBlocks = computed(() => parseMarkdownTables(props.message.content));
const hasRenderableContent = computed(() =>
  contentBlocks.value.some((block) => block.type === "table" || block.content.trim().length > 0),
);
const usesBusinessRenderer = computed(
  () =>
    props.message.business?.kind === "analytics" || props.message.business?.kind === "lookup",
);
const showRetrievalActivity = computed(
  () =>
    props.message.role === "assistant" &&
    props.message.status === "streaming" &&
    props.message.activity === "retrieving" &&
    !hasRenderableContent.value &&
    !props.message.table &&
    !props.message.answerView,
);

watch(
  isThinking,
  (active) => {
    stopTimer();
    elapsedMs.value = 0;
    if (!active) {
      return;
    }
    thinkingStartedAt = Date.now();
    timer = setInterval(() => {
      elapsedMs.value = Date.now() - thinkingStartedAt;
    }, 100);
  },
  { immediate: true },
);

onBeforeUnmount(stopTimer);

function stopTimer(): void {
  if (!timer) {
    return;
  }
  clearInterval(timer);
  timer = null;
}

interface TextBlock {
  type: "text";
  content: string;
}

interface TableBlock {
  type: "table";
  columns: string[];
  rows: string[][];
}

type ContentBlock = TextBlock | TableBlock;

function parseMarkdownTables(content: string): ContentBlock[] {
  const lines = content.split(/\r?\n/);
  const blocks: ContentBlock[] = [];
  let textBuffer: string[] = [];
  let index = 0;

  const flushText = () => {
    const text = textBuffer.join("\n").trim();
    if (text) {
      for (const paragraph of text.split(/\n{2,}/)) {
        const trimmed = paragraph.trim();
        if (trimmed) {
          blocks.push({ type: "text", content: trimmed });
        }
      }
    }
    textBuffer = [];
  };

  while (index < lines.length) {
    if (isMarkdownTableStart(lines, index)) {
      flushText();
      const columns = splitTableRow(lines[index]);
      index += 2;
      const rows: string[][] = [];
      while (index < lines.length && isPipeRow(lines[index])) {
        rows.push(splitTableRow(lines[index]));
        index += 1;
      }
      blocks.push({ type: "table", columns, rows });
      continue;
    }
    textBuffer.push(lines[index]);
    index += 1;
  }

  flushText();
  return blocks;
}

function isMarkdownTableStart(lines: string[], index: number): boolean {
  return isPipeRow(lines[index]) && index + 1 < lines.length && isSeparatorRow(lines[index + 1]);
}

function isPipeRow(line: string): boolean {
  return line.trim().includes("|");
}

function isSeparatorRow(line: string): boolean {
  const cells = splitTableRow(line);
  return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell.trim()));
}

function splitTableRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}
</script>

<template>
  <article
    class="message"
    :class="[`message--${message.role}`, { 'message--business': usesBusinessRenderer }]"
  >
    <header class="message__meta">
      <span>{{ message.role === "user" ? "用户" : "助手" }}</span>
      <button
        v-if="isThinking"
        type="button"
        class="thinking-chip"
        title="查看本次处理过程"
        @click="emit('openProcessing', message)"
      >
        <i aria-hidden="true" />
        思考中 {{ thinkingSeconds }}s
      </button>
      <span v-else-if="message.status === 'error'">失败</span>
      <span v-else-if="message.citations.length">{{ message.citations.length }} 条引用</span>
    </header>

    <AnswerViewRenderer
      v-if="message.answerView"
      :view-model="message.answerView"
    />

    <BusinessMessageRenderer
      v-else-if="usesBusinessRenderer && message.business && message.status !== 'streaming'"
      :payload="message.business"
      @prompt="emit('businessPrompt', $event)"
    />

    <TransitionGroup v-else-if="hasRenderableContent" name="stream-block" tag="div" class="message__blocks">
      <template v-for="(block, index) in contentBlocks" :key="`${block.type}-${index}`">
        <p v-if="block.type === 'text'" class="message__content">{{ block.content }}</p>
        <DynamicResultTable v-else title="表格结果" :columns="block.columns" :rows="block.rows" />
      </template>
    </TransitionGroup>
    <p v-else-if="showRetrievalActivity" class="message__activity" aria-live="polite">
      正在检索知识库并整理回答，请稍等
      <span class="wave-dots" aria-hidden="true">
        <span>.</span>
        <span>.</span>
        <span>.</span>
      </span>
    </p>
    <p
      v-else-if="!message.table && message.status !== 'streaming'"
      class="message__content message__content--muted"
    >
      暂无可展示文本。
    </p>

    <DynamicResultTable
      v-if="message.table && !usesBusinessRenderer && !message.answerView"
      :title="message.table.table_name || '结构化查询结果'"
      :columns="message.table.columns"
      :rows="message.table.rows"
      :progressive="message.table.presentation?.progressive_reveal ?? false"
      :row-batch-size="message.table.presentation?.row_batch_size ?? 4"
    />

    <CitationBadges
      v-if="message.role === 'assistant' && !message.answerView"
      :citations="message.citations"
      @open-source="emit('openCitationSource', { citation: $event, message })"
      @preview-source="emit('previewCitationSource', { citation: $event, message })"
    />
  </article>
</template>

<style scoped>
.message {
  max-width: min(88%, 1120px);
  border: 1px solid rgba(31, 35, 32, 0.1);
  border-radius: 16px;
  background: #fffefa;
  box-shadow: 0 10px 26px rgba(36, 35, 31, 0.05);
  padding: 14px 16px;
}

.message--user {
  justify-self: end;
  max-width: min(72%, 860px);
  border-color: rgba(47, 123, 93, 0.08);
  background: #e8f2ee;
  box-shadow: none;
}

.message--assistant {
  justify-self: start;
  width: fit-content;
  min-width: min(560px, 100%);
  margin-right: 2%;
}

.message--business {
  width: min(100%, 1120px);
  border: 0;
  background: transparent;
  box-shadow: none;
  padding: 0;
}

.message__meta {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 0.75rem;
  margin-bottom: 0.5rem;
  color: #76766d;
  font-size: 12px;
}

.thinking-chip {
  display: inline-flex;
  align-items: center;
  gap: 0.38rem;
  min-height: 1.45rem;
  border: 0;
  border-radius: 999px;
  background: #edf6f1;
  color: #2f6d55;
  cursor: pointer;
  padding: 0 0.55rem;
  font-size: 0.72rem;
  font-weight: 750;
}

.thinking-chip:hover,
.thinking-chip:focus-visible {
  background: #dceee4;
  outline: none;
}

.thinking-chip:focus-visible {
  box-shadow: 0 0 0 3px rgba(47, 109, 85, 0.2);
}

.thinking-chip i {
  width: 0.72rem;
  height: 0.72rem;
  border: 2px solid rgba(47, 109, 85, 0.22);
  border-top-color: #2f6d55;
  border-radius: 999px;
  animation: thinking-spin 0.78s linear infinite;
}

@keyframes thinking-spin {
  to {
    transform: rotate(360deg);
  }
}

.message__content {
  margin: 0;
  color: #2a2c27;
  font-size: 14px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.message__content + .message__content {
  margin-top: 0.75rem;
}

.message__blocks {
  display: grid;
  gap: 0.75rem;
}

.message__blocks .message__content + .message__content {
  margin-top: 0;
}

.stream-block-enter-active {
  transition:
    opacity 160ms ease-out,
    transform 160ms ease-out;
}

.stream-block-enter-from {
  opacity: 0;
  transform: translateY(4px);
}

.message__content--muted {
  color: #8a887e;
}

.message__activity {
  display: inline-flex;
  align-items: baseline;
  gap: 0.08rem;
  margin: 0;
  color: #2f3f36;
  font-size: 14px;
  line-height: 1.65;
  white-space: nowrap;
}

.wave-dots {
  display: inline-flex;
  width: 1.1rem;
  justify-content: space-between;
  color: #2f7b5d;
  font-weight: 800;
}

.wave-dots span {
  display: inline-block;
  animation: dot-wave 1.05s ease-in-out infinite;
}

.wave-dots span:nth-child(2) {
  animation-delay: 0.14s;
}

.wave-dots span:nth-child(3) {
  animation-delay: 0.28s;
}

@keyframes dot-wave {
  0%,
  60%,
  100% {
    opacity: 0.35;
    transform: translateY(0);
  }

  30% {
    opacity: 1;
    transform: translateY(-0.18rem);
  }
}

@media (max-width: 900px) {
  .message,
  .message--user {
    max-width: 100%;
  }

  .message--assistant {
    min-width: 0;
  }
}

@media (prefers-reduced-motion: reduce) {
  .thinking-chip i,
  .wave-dots span {
    animation: none;
  }

  .stream-block-enter-active {
    transition: none;
  }
}
</style>
