<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from "vue";
import { Check, Copy } from "@lucide/vue";

import AnswerFooter from "@/components/AnswerFooter.vue";
import ExecutionTaskProgress from "@/components/ExecutionTaskProgress.vue";
import AssistantAvatar from "@/components/AssistantAvatar.vue";
import UserAvatar from "@/components/UserAvatar.vue";
import ThinkingOrb from "@/components/ThinkingOrb.vue";
import DynamicResultTable from "@/components/DynamicResultTable.vue";
import SafeMarkdownContent from "@/components/chat-home/SafeMarkdownContent.vue";
import AnswerViewRenderer from "@/components/delivery/AnswerViewRenderer.vue";
import type { ChatMessage } from "@/stores/chat";
import type { SourceCitation as CitationItem } from "@/utils/citationSources";
import { copyPlainText } from "@/utils/copyPlainText";
import { formatMessageTimestamp } from "@/utils/dateTime";
import type { RouteClarification } from "@/types/events";
import type { IdentityUser } from "@/types/identity";

const BusinessMessageRenderer = defineAsyncComponent(
  () => import("@/components/business/BusinessMessageRenderer.vue"),
);

const props = defineProps<{
  message: ChatMessage;
  user?: Pick<IdentityUser, "display_name" | "username"> | null;
  active?: boolean;
  relatedConcepts?: { label: string; prompt: string }[];
  subjectChoice?: (NonNullable<RouteClarification["subject_choice"]> & {
    pendingId: string; expiresAt: string;
  }) | null;
  submitting?: boolean;
}>();

const emit = defineEmits<{
  openCitationSource: [payload: { citation: CitationItem; message: ChatMessage }];
  previewCitationSource: [payload: { citation: CitationItem | null; message: ChatMessage }];
  openProcessing: [message: ChatMessage];
  businessPrompt: [message: string];
  reanalyzeAttachment: [message: ChatMessage];
  subjectChoice: [payload: { pendingId: string; optionId: string }];
}>();

const copyState = ref<"idle" | "copied" | "error">("idle");
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;
const choiceExpired = ref(false);
let expiryTimer: ReturnType<typeof setTimeout> | undefined;
watch(() => props.subjectChoice, choice => {
  clearTimeout(expiryTimer);
  const remaining = choice ? Date.parse(choice.expiresAt) - Date.now() : 0;
  choiceExpired.value = remaining <= 0;
  if (typeof window !== "undefined" && remaining > 0) expiryTimer = setTimeout(() => { choiceExpired.value = true; }, remaining);
}, { immediate: true });
onBeforeUnmount(() => clearTimeout(expiryTimer));

const isThinking = computed(
  () =>
    props.active &&
    props.message.role === "assistant" &&
    props.message.status === "streaming" &&
    !hasRenderableContent.value &&
    !props.message.table &&
    !props.message.answerView,
);
const justCompleted = ref(false);
let completionTimer: ReturnType<typeof setTimeout> | undefined;
watch(() => [props.message.status, props.active] as const, ([status, active], [previousStatus, wasActive]) => {
  clearTimeout(completionTimer);
  // A hydrated complete message never plays the completion animation.
  justCompleted.value = Boolean(active && wasActive && previousStatus === "streaming" && status === "complete");
  if (justCompleted.value) completionTimer = setTimeout(() => { justCompleted.value = false; }, 600);
});
onBeforeUnmount(() => clearTimeout(completionTimer));
const avatarState = computed(() => {
  if (!props.active) return "default";
  if (justCompleted.value) return "done";
  if (props.message.status !== "streaming") return "default";
  const phase = props.message.executionProgress?.phase;
  return props.message.activity === "retrieving" && (!phase || phase === "execution") ? "retrieving" : "thinking";
});
const thinkingOrbState = computed(() => {
  if (props.message.activity === "retrieving") return "searching";
  switch (props.message.executionProgress?.phase) {
    case "evidence": return "weaving";
    case "analysis": return "solving";
    case "delivery": return "composing";
    default: return "working";
  }
});
const observedElapsedMs = ref<number | null>(null);
let elapsedTimer: ReturnType<typeof setInterval> | undefined;
let timingStartedAt: number | null = null;
watch(() => [props.active, props.message.status, props.message.id] as const, ([active, status]) => {
  clearInterval(elapsedTimer);
  if (timingStartedAt !== null) observedElapsedMs.value = Math.max(0, Date.now() - timingStartedAt);
  timingStartedAt = null;
  if (!active || status !== "streaming") return;
  const startedAt = props.message.traceSnapshot?.startedAt ?? Date.now();
  timingStartedAt = startedAt;
  const tick = () => { observedElapsedMs.value = Math.max(0, Date.now() - startedAt); };
  tick();
  if (typeof window !== "undefined") elapsedTimer = setInterval(tick, 1000);
}, { immediate: true });
onBeforeUnmount(() => clearInterval(elapsedTimer));
const processingDuration = computed(() => {
  const serverMs = props.message.traceSnapshot?.latencyMs;
  const measured = props.message.status !== "streaming" && typeof serverMs === "number"
    && Number.isFinite(serverMs) && serverMs >= 0;
  const milliseconds = measured ? serverMs : observedElapsedMs.value;
  if (milliseconds === null) return null;
  return {
    label: props.message.status === "streaming" ? `${Math.floor(milliseconds / 1000)} 秒`
      : `用时 ${(milliseconds / 1000).toFixed(2)} 秒`,
    title: measured ? "服务端记录的本次处理时间" : "本页计时的本次处理时间",
  };
});
const hasRenderableContent = computed(() => props.message.content.trim().length > 0);
const canCopy = computed(
  () => hasRenderableContent.value && props.message.status !== "streaming",
);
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
  <div class="message-row" :class="[`message-row--${message.role}`, { 'message-row--thinking': isThinking }]">
  <AssistantAvatar v-if="message.role === 'assistant'" class="message-row__avatar" :state="avatarState" />
  <UserAvatar v-else class="message-row__avatar" :user="user" />
  <button v-if="isThinking" class="assistant-thinking" type="button" title="查看本次处理过程" aria-label="查看本次处理过程" @click="emit('openProcessing', message)">
    <span role="status" aria-label="助手正在处理请求" aria-live="polite">助手</span>
    <ThinkingOrb :state="thinkingOrbState" :size="20" />
    <span>{{ avatarState === 'retrieving' ? '正在检索资料' : '正在思考' }}</span>
    <span v-if="processingDuration" class="message__duration" :title="processingDuration.title">{{ processingDuration.label }}</span>
  </button>
  <article
    v-else
    class="message"
    :aria-label="message.role === 'user' ? '用户消息' : '助手回答'"
    :class="[`message--${message.role}`, { 'message--business': usesBusinessRenderer }]"
  >
    <header v-if="message.role === 'assistant'" class="message__meta">
      <span>DHE 助手</span>
      <span v-if="message.status === 'error'" class="message__error-label">处理失败</span>
      <span v-else-if="message.status === 'streaming'">正在生成</span>
    </header>

    <button v-if="message.role === 'assistant' && processingDuration && !message.executionProgress"
      type="button" class="message__processing" @click="emit('openProcessing', message)">
      <span>查看处理过程</span><span class="message__duration" :title="processingDuration.title">{{ processingDuration.label }}</span>
    </button>

    <ExecutionTaskProgress
      v-if="message.executionProgress"
      :progress="message.executionProgress"
      :interrupted="message.status === 'error'"
    />

    <AnswerViewRenderer
      v-if="rendersAnswerView && message.answerView"
      :view-model="message.answerView"
      compact-sources
      external-sources
      @open-source="emit('openCitationSource', { citation: $event, message })"
    />

    <BusinessMessageRenderer
      v-else-if="usesBusinessRenderer && message.business && message.status !== 'streaming'"
      :payload="message.business"
      @prompt="emit('businessPrompt', $event)"
    />

    <SafeMarkdownContent v-else-if="hasRenderableContent" :content="message.content" />
    <div v-if="subjectChoice" class="subject-choices" role="group" aria-label="确认查询主体">
      <template v-if="!choiceExpired">
        <button v-for="option in subjectChoice.options" :key="option.option_id" type="button"
          :disabled="submitting" @click="emit('subjectChoice', { pendingId: subjectChoice.pendingId, optionId: option.option_id })">
          {{ option.label }}
        </button>
        <button v-if="subjectChoice.all_option_id" type="button" :disabled="submitting"
          @click="emit('subjectChoice', { pendingId: subjectChoice.pendingId, optionId: subjectChoice.all_option_id })">都看一下</button>
        <p>也可以在输入框补充完整公司名称，我会继续原来的查询。</p>
      </template>
      <p v-else role="status">该选择已过期，请重新提出原问题。</p>
    </div>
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

    <AnswerFooter v-if="message.role === 'assistant'" :message="message" :related-concepts="relatedConcepts"
      @open-source="emit('openCitationSource', { citation: $event, message })"
      @preview-source="emit('previewCitationSource', { citation: $event, message })"
      @concept="emit('businessPrompt', $event)" @processing="emit('openProcessing', message)"
      @reanalyze="emit('reanalyzeAttachment', message)" />
    <footer
      v-else-if="canCopy || messageTimestamp"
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
  </div>
</template>

<style scoped>
.message-row { display: flex; align-items: flex-start; gap: 9px; min-width: 0; }
.message-row--user { flex-direction: row-reverse; }
.message-row--user > .message-row__avatar { display: none; }
.message-row--assistant > .message-row__avatar { width: 18px; height: 18px; margin-top: 2px; }
.message-row--thinking .message-row__avatar { margin-top: 0; }
.subject-choices { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--c-border); }
.subject-choices button { margin: 0 8px 8px 0; padding: 7px 12px; max-width: 100%; overflow-wrap: anywhere; border: 1px solid var(--c-border); border-radius: 16px; background: var(--c-surface); color: var(--c-brand-link); font: inherit; cursor: pointer; }
.subject-choices button:hover { border-color: var(--c-brand-link); }
.subject-choices button:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.subject-choices button:disabled { opacity: .5; cursor: wait; }
.subject-choices p { margin: 2px 0 0; font-size: 13px; color: var(--c-text-sub); }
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
.message__duration { color: var(--c-text-sub); font-size: 11px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.message__processing { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; margin: 0 0 14px; border: 0; border-radius: 4px; padding: 0; background: transparent; color: var(--c-text-sub); font: inherit; font-size: 12px; cursor: pointer; }
.message__processing:hover { color: var(--c-brand-link); }
.message__processing:focus-visible { outline: var(--focus-outline); outline-offset: 4px; }
.message__error-label { color: var(--c-danger); }

.message {
  min-width: 0;
  max-width: 100%;
}

.message--user {
  justify-self: end;
  max-width: min(82%, 640px);
}

.message--user :deep(.safe-markdown) {
  gap: 8px;
  border-radius: 16px 16px 5px 16px;
  background: var(--c-copper-soft);
  padding: 12px 17px;
  font-size: 14px;
  line-height: 1.75;
}

.message--assistant {
  justify-self: start;
  flex: 1;
  width: 100%;
  border: 0;
  background: transparent;
  box-shadow: none;
  padding: 0;
}

.message--business {
  width: 100%;
  border: 0;
  background: transparent;
  box-shadow: none;
  padding: 0;
}

.message__meta {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 12px;
  min-height: 22px;
  margin-bottom: 10px;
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
  opacity: 0.65;
  pointer-events: auto;
  transform: none;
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

.copy-action:focus-visible {
  outline: var(--focus-outline);
  outline-offset: 2px;
}

@media (max-width: 900px) {
  .message--user {
    max-width: 94%;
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

  .copy-action {
    width: 44px;
    min-height: 44px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .message__actions {
    transition: none;
  }
}
</style>
