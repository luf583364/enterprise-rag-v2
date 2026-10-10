<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref } from "vue";
import { Check, Copy, RotateCcw } from "@lucide/vue";

import CitationBadges from "@/components/CitationBadges.vue";
import ExecutionTaskProgress from "@/components/ExecutionTaskProgress.vue";
import ThinkingOrb from "@/components/ThinkingOrb.vue";
import DynamicResultTable from "@/components/DynamicResultTable.vue";
import SafeMarkdownContent from "@/components/chat-home/SafeMarkdownContent.vue";
import AnswerViewRenderer from "@/components/delivery/AnswerViewRenderer.vue";
import type { ChatMessage } from "@/stores/chat";
import type { SourceCitation as CitationItem } from "@/utils/citationSources";
import { copyPlainText } from "@/utils/copyPlainText";
import { formatMessageTimestamp } from "@/utils/dateTime";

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
  reanalyzeAttachment: [message: ChatMessage];
}>();

const copyState = ref<"idle" | "copied" | "error">("idle");
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

const isThinking = computed(
  () =>
    props.message.role === "assistant" &&
    props.message.status === "streaming" &&
    !hasRenderableContent.value &&
    !props.message.table &&
    !props.message.answerView,
);
const thinkingOrbState = computed(() => {
  if (props.message.activity === "retrieving") return "searching";
  switch (props.message.executionProgress?.phase) {
    case "evidence": return "weaving";
    case "analysis": return "solving";
    case "delivery": return "composing";
    default: return "working";
  }
});
const hasRenderableContent = computed(() => props.message.content.trim().length > 0);
const canCopy = computed(
  () => hasRenderableContent.value && props.message.status !== "streaming",
);
const canReanalyze = computed(() => {
  if (props.message.role !== "assistant" || props.message.status === "streaming") return false;
  if (props.message.attachmentAnalysisRequest) return true;
  const view = props.message.answerView;
  return view?.schema_version === "answer-view-model.v1"
    && view?.citations.length && view.citations.every((item) => item.source_type === "temporary_attachment");
});
const messageTimestamp = computed(() =>
  props.message.createdAt
    ? formatMessageTimestamp(props.message.createdAt)
    : "",
);
const usesBusinessRenderer = computed(
  () =>
    props.message.business?.kind === "analytics" || props.message.business?.kind === "lookup",
);
// Delivery owns every approved AnswerView, including temporary-attachment
// analyses. Rendering one common view prevents a document response from
// bypassing the verified headings, limitations, citations, and table rules.
const rendersAnswerView = computed(() => Boolean(props.message.answerView));
onBeforeUnmount(() => {
  if (copyResetTimer) clearTimeout(copyResetTimer);
});

async function copyMessage(): Promise<void> {
  if (!canCopy.value) return;
  copyState.value = (await copyPlainText(props.message.content)) ? "copied" : "error";
  if (copyResetTimer) clearTimeout(copyResetTimer);
  copyResetTimer = setTimeout(() => {
    copyState.value = "idle";
  }, 1_800);
}
</script>

<template>
  <button v-if="isThinking" class="assistant-thinking" type="button" title="查看本次处理过程" aria-label="查看本次处理过程" @click="emit('openProcessing', message)">
    <span role="status" aria-label="助手正在处理请求" aria-live="polite">助手</span>
    <ThinkingOrb :state="thinkingOrbState" :size="20" />
  </button>
  <article
    v-else
    class="message"
    :class="[`message--${message.role}`, { 'message--business': usesBusinessRenderer }]"
  >
    <header class="message__meta">
      <span>{{ message.role === "user" ? "用户" : "助手" }}</span>
      <span v-if="message.status === 'error'">失败</span>
      <span v-else-if="message.citations.length">{{ message.citations.length }} 条引用</span>
    </header>

    <ExecutionTaskProgress
      v-if="message.executionProgress"
      :progress="message.executionProgress"
      :interrupted="message.status === 'error'"
    />

    <AnswerViewRenderer
      v-if="rendersAnswerView && message.answerView"
      :view-model="message.answerView"
      @open-source="emit('openCitationSource', { citation: $event, message })"
    />

    <BusinessMessageRenderer
      v-else-if="usesBusinessRenderer && message.business && message.status !== 'streaming'"
      :payload="message.business"
      @prompt="emit('businessPrompt', $event)"
    />

    <SafeMarkdownContent v-else-if="hasRenderableContent" :content="message.content" />
    <p
      v-if="!hasRenderableContent && !rendersAnswerView && !usesBusinessRenderer && !message.table && message.status !== 'streaming'"
      class="message__content message__content--muted"
    >
      暂无可展示文本。
    </p>

    <DynamicResultTable
      v-if="message.table && !usesBusinessRenderer && !rendersAnswerView"
      :title="message.table.table_name || '结构化查询结果'"
      :columns="message.table.columns"
      :rows="message.table.rows"
      :progressive="message.table.presentation?.progressive_reveal ?? false"
      :row-batch-size="message.table.presentation?.row_batch_size ?? 4"
    />

    <CitationBadges
      v-if="message.role === 'assistant' && !rendersAnswerView"
      :citations="message.citations"
      @open-source="emit('openCitationSource', { citation: $event, message })"
      @preview-source="emit('previewCitationSource', { citation: $event, message })"
    />

    <p
      v-if="message.status === 'error' && (rendersAnswerView || usesBusinessRenderer)"
      class="message__interruption"
      role="alert"
    >
      本次回答未完成，当前展示内容可能不完整，请重试。
    </p>
    <div v-if="message.role === 'assistant' && message.status === 'error'" class="message__failure-help">
      <span>{{ message.requestId ? '如需协助，可将处理详情中的请求编号提供给管理员。' : '可查看失败阶段与提示；如需协助，请联系管理员。' }}</span>
      <button type="button" @click="emit('openProcessing', message)">查看处理详情</button>
    </div>

    <footer
      v-if="canCopy || canReanalyze || messageTimestamp"
      class="message__actions"
      :class="{ 'is-visible': copyState !== 'idle' }"
    >
      <p class="sr-only" role="status" aria-live="polite">
        {{ copyState === "copied" ? "内容已复制" : copyState === "error" ? "复制失败" : "" }}
      </p>
      <time
        v-if="messageTimestamp"
        class="message__timestamp"
        :datetime="message.createdAt"
      >
        {{ messageTimestamp }}
      </time>
      <button
        v-if="canReanalyze"
        type="button"
        class="reanalyze-action"
        aria-label="重新分析"
        @click="emit('reanalyzeAttachment', message)"
      >
        <RotateCcw :size="16" aria-hidden="true" />
        <span class="reanalyze-action__tooltip" aria-hidden="true">重新分析</span>
      </button>
      <button
        v-if="canCopy"
        type="button"
        class="copy-action"
        :class="{ 'is-copied': copyState === 'copied', 'is-error': copyState === 'error' }"
        :aria-label="message.role === 'user' ? '复制用户问题' : '复制助手回答'"
        :title="
          copyState === 'copied' ? '已复制' : copyState === 'error' ? '复制失败，请重试' : '复制内容'
        "
        @click="copyMessage"
      >
        <Check v-if="copyState === 'copied'" :size="14" aria-hidden="true" />
        <Copy v-else :size="14" aria-hidden="true" />
        <span class="sr-only">
          {{ copyState === "copied" ? "已复制" : copyState === "error" ? "重试复制" : "复制" }}
        </span>
      </button>
    </footer>
  </article>
</template>

<style scoped>
.message__interruption {
  padding: 10px 12px;
  border: 1px solid var(--c-danger);
  border-radius: 8px;
  color: var(--c-danger);
  background: var(--c-danger-bg);
}

.message__failure-help { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--c-border); color: var(--c-text-sub); font-size: 13px; }
.message__failure-help button { border: 0; background: transparent; padding: 6px 0; color: var(--c-brand-link); font-size: 13px; font-weight: 600; cursor: pointer; }

.assistant-thinking {
  display: inline-flex;
  justify-self: start;
  align-items: center;
  gap: 8px;
  min-height: 28px;
  border: 0;
  border-radius: 4px;
  padding: 0;
  background: transparent;
  color: var(--c-text-sub);
  font-size: 13px;
  cursor: pointer;
}
.assistant-thinking:hover { color: var(--c-brand-link); }
.assistant-thinking:focus-visible { outline: var(--focus-outline); outline-offset: 4px; }

.message {
  max-width: min(88%, 960px);
  border: 1px solid rgba(31, 35, 32, 0.1);
  border-radius: 16px;
  background: var(--c-surface-soft);
  box-shadow: 0 10px 26px rgba(36, 35, 31, 0.05);
  padding: 14px 16px;
}

.message--user {
  justify-self: end;
  max-width: min(72%, 860px);
  border-color: rgba(var(--c-brand-rgb), 0.08);
  background: var(--c-brand-soft);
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
  color: var(--c-text-sub);
  font-size: 12px;
}

.message__content {
  margin: 0;
  color: var(--c-text);
  font-size: 15px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.message__content--muted {
  color: var(--c-text-muted);
}

.message__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  justify-content: flex-end;
  min-height: 24px;
  margin-top: 4px;
  opacity: 0;
  pointer-events: none;
  transform: translateY(2px);
  transition:
    opacity 120ms ease-out,
    transform 120ms ease-out;
}

.message__timestamp {
  color: var(--c-text-muted);
  font-size: 11px;
  line-height: 24px;
  white-space: nowrap;
}

.message:hover .message__actions,
.message:focus-within .message__actions,
.message__actions.is-visible {
  opacity: 1;
  pointer-events: auto;
  transform: translateY(0);
}

.copy-action {
  display: inline-flex;
  flex: 0 0 auto;
  width: 32px;
  height: 32px;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: var(--r-md);
  background: transparent;
  padding: 0;
  color: var(--c-text-muted);
  cursor: pointer;
}

.copy-action:hover,
.copy-action:focus-visible {
  background: var(--c-surface-hover);
  color: var(--c-brand-link);
}

.copy-action.is-copied {
  color: var(--c-success);
}

.copy-action.is-error {
  color: var(--c-danger);
}

.reanalyze-action {
  position: relative;
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  padding: 0;
  border: 1px solid var(--c-border);
  border-radius: 50%;
  background: transparent;
  color: var(--c-brand-link);
  font-size: 13px;
  font-weight: 600;
  line-height: 20px;
  white-space: nowrap;
  cursor: pointer;
}

.reanalyze-action:hover {
  border-color: var(--c-brand-link);
  background: var(--c-brand-soft);
}

.reanalyze-action:active {
  background: var(--c-brand-soft);
  color: var(--c-brand-hover);
}

.reanalyze-action__tooltip {
  position: absolute;
  right: 0;
  bottom: calc(100% + 8px);
  z-index: 1;
  padding: 5px 9px;
  border-radius: var(--r-md);
  background: var(--c-text);
  color: var(--c-surface);
  box-shadow: var(--sh-1);
  font-size: 12px;
  font-weight: 400;
  line-height: 20px;
  white-space: nowrap;
  opacity: 0;
  pointer-events: none;
  transition: opacity 120ms ease-out;
}

.reanalyze-action:hover .reanalyze-action__tooltip,
.reanalyze-action:focus-visible .reanalyze-action__tooltip {
  opacity: 1;
}

.reanalyze-action:focus-visible,
.copy-action:focus-visible {
  outline: var(--focus-outline);
  outline-offset: 2px;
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

@media (hover: none), (pointer: coarse) {
  .message__actions {
    opacity: 0.62;
    pointer-events: auto;
    transform: none;
  }

  .message__timestamp {
    display: none;
  }

  .reanalyze-action,
  .copy-action {
    width: 44px;
    min-height: 44px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .message__actions,
  .reanalyze-action__tooltip {
    transition: none;
  }
}
</style>
