<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from "vue";
import { Check, Copy } from "@lucide/vue";
import brandSealUrl from "@/assets/dhe-brand-seal-sidebar.png";

import AnswerFooter from "@/components/AnswerFooter.vue";
import ExecutionTaskProgress from "@/components/ExecutionTaskProgress.vue";
import AssistantAvatar from "@/components/AssistantAvatar.vue";
import UserAvatar from "@/components/UserAvatar.vue";
import ThinkingOrb from "@/components/ThinkingOrb.vue";
import DynamicResultTable from "@/components/DynamicResultTable.vue";
import SafeMarkdownContent from "@/components/chat-home/SafeMarkdownContent.vue";
import MessageAttachments from "@/components/dialogue/MessageAttachments.vue";
import SkillRunPanel from "@/components/dialogue/SkillRunPanel.vue";
import type { ChatAttachmentItem } from "@/types/chatAttachments";
import AnswerViewRenderer from "@/components/delivery/AnswerViewRenderer.vue";
import { attachmentReadingTitle } from "@/components/delivery/attachmentReading";
import DeliveryDraftRenderer from "@/components/delivery/DeliveryDraftRenderer.vue";
import VerifiedSectionsRenderer from "@/components/delivery/VerifiedSectionsRenderer.vue";
import type { ChatMessage } from "@/stores/chat";
import type { SourceCitation as CitationItem } from "@/utils/citationSources";
import { copyPlainText } from "@/utils/copyPlainText";
import { formatMessageTimestamp } from "@/utils/dateTime";
import { CLIENT_STREAM_STOPPED, messageRecovery } from "@/utils/messageRecovery";
import { isRouteFailure } from "@/utils/chatHistory";
import { useStreamingText } from "@/composables/useStreamingText";
import type { RouteClarification } from "@/types/events";
import type { IdentityUser } from "@/types/identity";

const BusinessMessageRenderer = defineAsyncComponent(
  () => import("@/components/business/BusinessMessageRenderer.vue"),
);

const props = defineProps<{
  message: ChatMessage;
  sessionId?: string;
  attachments?: ChatAttachmentItem[];
  user?: Pick<IdentityUser, "display_name" | "username"> | null;
  active?: boolean;
  reportMode?: boolean;
  relatedConcepts?: { label: string; prompt: string }[];
  subjectChoice?: (NonNullable<RouteClarification["subject_choice"]> & {
    pendingId: string; expiresAt: string;
  }) | null;
  submitting?: boolean;
  clarification?: { expiresAt: string } | null;
  canFocusComposer?: boolean;
}>();

const emit = defineEmits<{
  openCitationSource: [payload: { citation: CitationItem; message: ChatMessage }];
  previewCitationSource: [payload: { citation: CitationItem | null; message: ChatMessage }];
  openProcessing: [message: ChatMessage];
  businessPrompt: [message: string];
  reanalyzeAttachment: [message: ChatMessage];
  subjectChoice: [payload: { pendingId: string; optionId: string }];
  focusComposer: [];
  readingInteraction: [];
  textRevealed: [];
}>();

const { text: visibleContent, isRevealing } = useStreamingText(() => props.message,
  () => Boolean(props.active && props.message.role === "assistant" &&
    (!["analytics", "lookup"].includes(props.message.business?.kind ?? "") ||
      props.message.answerView?.blocks.some(block => block.kind === "summary"))));
watch(visibleContent, () => { if (props.active) emit("textRevealed"); }, { flush: "post" });

const copyState = ref<"idle" | "copied" | "error">("idle");
const answerRenderer = ref<InstanceType<typeof AnswerViewRenderer> | null>(null);
const draftRenderer = ref<InstanceType<typeof DeliveryDraftRenderer> | null>(null);
const draftRevealing = ref(false);
const useFinalReading = computed(() => props.message.status === "complete" && Boolean(attachmentReadingTitle(props.message.answerView)));

function answerCopyText(): string {
  const text = [answerRenderer.value?.copyText() ?? draftRenderer.value?.copyText() ?? "",
    props.message.shipmentFollowup].filter(Boolean).join("\n\n");
  if (props.message.status !== "error") return text;
  const status = props.message.answerView?.status;
  return status ? `${text}\n\n${{ ready: "结果已完成，但连接已中断。", partial: "部分交付，请注意结果中的限制。", failed: "交付失败。", refused: "当前请求已拒绝。" }[status]}`
    : `${text}\n\n本次回答未完成，内容可能不完整。`;
}
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;
const choiceExpired = ref(false);
let expiryTimer: ReturnType<typeof setTimeout> | undefined;
watch(() => props.clarification?.expiresAt ?? props.subjectChoice?.expiresAt, expiresAt => {
  clearTimeout(expiryTimer);
  const checkExpiry = () => {
    const remaining = expiresAt ? Date.parse(expiresAt) - Date.now() : 0;
    choiceExpired.value = !Number.isFinite(remaining) || remaining <= 0;
    if (typeof window !== "undefined" && !choiceExpired.value)
      expiryTimer = setTimeout(checkExpiry, Math.min(remaining, 2_147_483_647));
  };
  checkExpiry();
}, { immediate: true });
onBeforeUnmount(() => clearTimeout(expiryTimer));

const awaitingClarification = computed(() => props.message.traceSnapshot?.route?.route === "clarify"
  && !isRouteFailure(props.message.traceSnapshot?.route));
const isProcessing = computed(() => props.active && props.message.role === "assistant"
  && props.message.status === "streaming" && !awaitingClarification.value
  && (!props.message.executionProgress || props.message.executionProgress.status === "running"));
const isThinking = computed(
  () =>
    isProcessing.value &&
    !props.message.executionProgress &&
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
  if (!isProcessing.value) return "default";
  const phase = props.message.executionProgress?.phase;
  return props.message.activity === "retrieving" && (!phase || phase === "execution") ? "retrieving" : "thinking";
});
const thinkingOrbState = computed(() => {
  switch (props.message.executionProgress?.phase) {
    case "planning": return "working";
    case "evidence": return "weaving";
    case "analysis": return "solving";
    case "delivery": return "composing";
    default: return props.message.activity === "retrieving" ? "searching" : "working";
  }
});
const thinkingLabel = computed(() => props.message.executionProgress?.phase === "execution"
  && thinkingOrbState.value === "working" ? "正在处理" : ({
  working: "正在思考", searching: "正在检索资料", weaving: "正在处理",
  solving: "正在处理", composing: "正在整理回答",
})[thinkingOrbState.value]);
const observedElapsedMs = ref<number | null>(null);
let elapsedTimer: ReturnType<typeof setInterval> | undefined;
let timingStartedAt: number | null = null;
watch(() => [isProcessing.value, props.message.id] as const, ([processing]) => {
  clearInterval(elapsedTimer);
  if (timingStartedAt !== null) observedElapsedMs.value = Math.max(0, Date.now() - timingStartedAt);
  timingStartedAt = null;
  if (!processing) return;
  const startedAt = props.message.traceSnapshot?.startedAt ?? Date.now();
  timingStartedAt = startedAt;
  const tick = () => { observedElapsedMs.value = Math.max(0, Date.now() - startedAt); };
  tick();
  if (typeof window !== "undefined") elapsedTimer = setInterval(tick, 1000);
}, { immediate: true });
onBeforeUnmount(() => clearInterval(elapsedTimer));
const processingDuration = computed(() => {
  const serverMs = props.message.traceSnapshot?.latencyMs;
  const measured = !isProcessing.value && typeof serverMs === "number"
    && Number.isFinite(serverMs) && serverMs >= 0;
  const milliseconds = measured ? serverMs : observedElapsedMs.value;
  if (milliseconds === null) return null;
  return {
    label: isProcessing.value ? `${Math.floor(milliseconds / 1000)} 秒`
      : `用时 ${Math.round(milliseconds / 1000)} 秒`,
    title: measured ? "服务端记录的本次处理时间" : "本页计时的本次处理时间",
  };
});
const hasRenderableContent = computed(() => props.message.content.trim().length > 0);
const canCopy = computed(
  () => hasRenderableContent.value && props.message.status !== "streaming" && !isRevealing.value,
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
const rendersAnswerView = computed(() => Boolean(props.message.answerView) && !isRevealing.value);
const locallyStopped = computed(() => props.message.business?.diagnostics.error_code === CLIENT_STREAM_STOPPED);
const deliveryFailureLabel = computed(() => props.message.answerView?.status === "refused" ? "已拒绝"
  : props.message.answerView?.status === "failed" ? "交付失败" : null);
const processingLabel = computed(() => {
  if (locallyStopped.value) return "输出已停止";
  if (props.message.answerView) return { ready: "回答已完成", partial: "部分交付", refused: "已拒绝", failed: "交付失败" }[props.message.answerView.status];
  if (props.message.status === "error") return deliveryFailureLabel.value ?? "回答未完成";
  if (awaitingClarification.value) return "等待补充条件";
  if (isProcessing.value) return thinkingLabel.value;
  if (deliveryFailureLabel.value) return deliveryFailureLabel.value;
  return props.message.status === "complete" ? "回答已完成" : "状态待确认";
});
const completedSuccessfully = computed(() => props.message.status === "complete"
  && !locallyStopped.value && !awaitingClarification.value
  && (!props.message.answerView || props.message.answerView.status === "ready"));
const recovery = computed(() => {
  const message = props.message;
  if (locallyStopped.value || message.role !== "assistant"
    || (usesBusinessRenderer.value && !rendersAnswerView.value)) return null;
  if (message.status === "streaming" || isRevealing.value || (draftRevealing.value && !useFinalReading.value)) return null;
  const status = message.business?.status;
  if (status === "no_data" && message.status === "complete"
    && (message.answerView?.citations ?? message.citations).some((item) => item.source_type === "db_row")) return null;
  if (message.status !== "error" && !["no_data", "capability_not_ready", "source_binding_not_ready",
    "source_unavailable", "permission_denied", "failed"].includes(status ?? "")) return null;
  const route = message.traceSnapshot?.route;
  const reasons = route?.flags.reason_codes;
  return messageRecovery(status, [message.business?.diagnostics.error_code, route?.reason,
    ...(Array.isArray(reasons) ? reasons : []), ...(message.answerView?.reason_codes ?? [])]
    .filter((code): code is string => typeof code === "string"));
});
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
  <AssistantAvatar v-if="message.role === 'assistant' && !reportMode" class="message-row__avatar" :state="avatarState" />
  <UserAvatar v-else-if="message.role === 'user'" class="message-row__avatar" :user="user" />
  <button v-if="isThinking && !reportMode" class="assistant-thinking" type="button" title="查看本次处理过程" aria-label="查看本次处理过程" @click="emit('openProcessing', message)">
    <span role="status" aria-label="助手正在处理请求" aria-live="polite">助手</span>
    <ThinkingOrb :state="thinkingOrbState" :size="20" />
    <span role="status" aria-live="polite">{{ thinkingLabel }}</span>
    <span v-if="processingDuration" class="message__duration" :title="processingDuration.title">{{ processingDuration.label }}</span>
  </button>
  <article
    v-if="!isThinking || reportMode"
    class="message"
    :aria-label="message.role === 'user' ? '用户消息' : '助手回答'"
    :class="[`message--${message.role}`, { 'message--business': usesBusinessRenderer }]"
  >
    <header v-if="message.role === 'assistant'" class="message__meta">
      <img v-if="reportMode" :src="brandSealUrl" alt="" width="20" height="20" />
      <span>DHE 助手</span>
      <time v-if="reportMode && messageTimestamp" :datetime="message.createdAt">{{ messageTimestamp }}</time>
      <span v-if="!message.executionProgress && message.status === 'error'" :class="locallyStopped ? 'message__stopped-label' : 'message__error-label'">{{ locallyStopped ? '已停止' : deliveryFailureLabel ?? '处理失败' }}</span>
      <span v-else-if="!message.executionProgress && isProcessing">正在生成</span>
    </header>
    <MessageAttachments v-if="message.role === 'user' && sessionId && message.attachmentRefs?.length"
      :session-id="sessionId" :refs="message.attachmentRefs" :items="attachments ?? []" />

    <button v-if="message.role === 'assistant' && !message.officeSkillRun && (reportMode || processingDuration) && !message.executionProgress"
      type="button" class="message__processing" @click="emit('openProcessing', message)">
        <ThinkingOrb v-if="isProcessing" :state="thinkingOrbState" :size="20" />
        <Check v-else-if="reportMode && completedSuccessfully" :size="15" aria-hidden="true" />
      <span>{{ reportMode ? processingLabel : '查看处理过程' }}</span><span v-if="processingDuration" class="message__duration" :title="processingDuration.title">{{ processingDuration.label }}</span>
    </button>

    <ExecutionTaskProgress
      v-if="message.role === 'assistant' && message.executionProgress"
      compact
      :progress="message.executionProgress"
      :result-status="message.answerView?.status"
      :session-id="sessionId"
      @reading-interaction="emit('readingInteraction')"
      :interrupted="message.status === 'error' || (!isProcessing && !awaitingClarification && message.executionProgress.status === 'running')"
      :awaiting-input="awaitingClarification"
      :fallback-elapsed-ms="isProcessing ? observedElapsedMs : message.traceSnapshot?.latencyMs ?? observedElapsedMs"
      :activity="isProcessing ? thinkingOrbState : undefined"
    />

    <SkillRunPanel v-if="message.officeSkillRun && sessionId === message.officeSkillRun.session_id"
      :key="message.officeSkillRun.run_id" :run-id="message.officeSkillRun.run_id" :session-id="message.officeSkillRun.session_id" />
    <AnswerViewRenderer
      v-else-if="rendersAnswerView && message.answerView && (!message.deliveryDraft || useFinalReading)"
      ref="answerRenderer"
      :view-model="message.answerView"
      :artifact-interrupted="message.status === 'error' || (reportMode && message.status !== 'complete')"
      :report-mode="reportMode"
      :external-status="Boolean(message.executionProgress) || reportMode"
      compact-sources
      external-sources
      @open-source="emit('openCitationSource', { citation: $event, message })"
    />

    <DeliveryDraftRenderer
      v-else-if="message.deliveryDraft"
      ref="draftRenderer"
      :draft="message.deliveryDraft"
      :interrupted="message.status === 'error'"
      :receiving="message.status === 'streaming'"
      :final-view="message.answerView"
      :active="active"
      @revealing="draftRevealing = $event"
      @text-revealed="emit('textRevealed')"
      @open-source="emit('openCitationSource', { citation: $event, message })"
    />
    <VerifiedSectionsRenderer
      v-else-if="message.status === 'streaming' && message.verifiedSections?.length"
      :sections="message.verifiedSections"
      :active="isProcessing"
      @text-revealed="emit('textRevealed')"
      @open-source="emit('openCitationSource', { citation: $event, message })"
    />
    <BusinessMessageRenderer
      v-else-if="usesBusinessRenderer && message.business && message.status !== 'streaming'"
      :payload="message.business"
      :report-mode="reportMode"
      @prompt="emit('businessPrompt', $event)"
    />

    <SafeMarkdownContent v-else-if="hasRenderableContent" :content="visibleContent" :streaming="message.status === 'streaming' || isRevealing" />
    <SafeMarkdownContent v-if="rendersAnswerView && message.shipmentFollowup" :content="message.shipmentFollowup" />
    <ul v-if="message.role === 'assistant' && message.agentFiles && sessionId === message.agentFiles.session_id"
      class="message__downloads" aria-label="生成的文件">
      <li v-for="file in message.agentFiles.files" :key="file.artifact_id">
        <a :href="file.url" :download="file.filename">下载 {{ file.filename }}</a>
      </li>
    </ul>
      <section v-if="clarification || subjectChoice" class="clarification-card" aria-label="补充查询条件">
        <strong>{{ choiceExpired ? '本次补充已过期' : '还需要一点信息' }}</strong>
        <details v-if="message.traceSnapshot?.context?.standalone_query" class="clarification-question">
          <summary>查看当前问题</summary>
          <p>{{ message.traceSnapshot.context.standalone_query }}</p>
        </details>
        <div v-if="subjectChoice" class="subject-choices" role="group" aria-label="确认查询主体">
          <template v-if="!choiceExpired">
            <button
              v-for="option in subjectChoice.options" :key="option.option_id" type="button"
              :disabled="submitting" @click="emit('subjectChoice', { pendingId: subjectChoice.pendingId, optionId: option.option_id })"
            >
              {{ option.label }}
            </button>
            <button
              v-if="subjectChoice.all_option_id" type="button" :disabled="submitting"
              @click="emit('subjectChoice', { pendingId: subjectChoice.pendingId, optionId: subjectChoice.all_option_id })"
            >
              都看一下
            </button>
            <p>也可以在输入框补充完整公司名称，我会继续原来的查询。</p>
          </template>
        </div>
        <p v-if="choiceExpired" role="status">本次补充已过期，请重新提出完整问题。</p>
        <template v-else>
          <p v-if="!subjectChoice">已确认的条件会保留。在输入框直接补充或更正即可。</p>
          <button v-if="canFocusComposer" type="button" :disabled="submitting" @click="emit('focusComposer')">补充条件</button>
        </template>
      </section>
    <p
      v-if="!hasRenderableContent && !rendersAnswerView && !usesBusinessRenderer && !message.table && !message.deliveryDraft && !message.officeSkillRun && message.status !== 'streaming'"
      class="message__content message__content--muted"
    >
      暂无可展示文本。
    </p>

    <DynamicResultTable
      v-if="message.table && !usesBusinessRenderer && !rendersAnswerView && !message.deliveryDraft"
      :title="message.table.table_name || '结构化查询结果'"
      :columns="message.table.columns"
      :rows="message.table.rows"
      :progressive="!reportMode && (message.table.presentation?.progressive_reveal ?? false)"
      :row-batch-size="message.table.presentation?.row_batch_size ?? 4"
    />

    <p
      v-if="message.status === 'error' && !deliveryFailureLabel && (rendersAnswerView || usesBusinessRenderer || message.deliveryDraft)"
      class="message__interruption"
      role="alert"
    >
      {{ message.answerView ? '连接已中断；已接收的结果已保留，结果状态以上方标识为准。' : '本次回答未完成，当前展示内容可能不完整，请重试。' }}
    </p>
      <div
        v-if="message.role === 'user' && (message.status === 'error' || (message.status === 'streaming' && !submitting))"
        class="message__failure-help" role="status"
      >
        <div>
          <strong>{{ message.status === 'error' ? '这条提问未完成' : '这条提问的状态尚待确认' }}</strong>
          <p>{{ message.status === 'error' ? '请检查连接后重新发送。' : '请刷新会话查看结果，避免重复发送。' }}</p>
        </div>
      </div>
      <div v-if="recovery" class="message__failure-help" role="status">
        <strong>{{ recovery.title }}</strong>
        <p>{{ recovery.hint }}
          <button type="button" @click="emit('openProcessing', message)">查看处理详情</button>
        </p>
      </div>

    <AnswerFooter v-if="message.role === 'assistant' && !message.officeSkillRun && message.status !== 'streaming' && !isRevealing && (useFinalReading || !draftRevealing)" :message="message" :session-id="sessionId" :related-concepts="relatedConcepts" :report-mode="reportMode"
      :copy-text="message.answerView || message.deliveryDraft ? answerCopyText : undefined"
      @open-source="emit('openCitationSource', { citation: $event, message })"
      @preview-source="emit('previewCitationSource', { citation: $event, message })"
      @concept="emit('businessPrompt', $event)" @processing="emit('openProcessing', message)"
      @reanalyze="emit('reanalyzeAttachment', message)" />
    <footer
      v-else-if="canCopy || messageTimestamp"
      class="message__actions"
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
  <div v-if="message.role === 'user' && message.status === 'error' && message.executionProgress" class="message-row message-row--assistant">
    <AssistantAvatar v-if="!reportMode" class="message-row__avatar" state="default" />
    <article class="message message--assistant" aria-label="未完成的处理记录">
      <header class="message__meta"><span>DHE 助手</span></header>
      <ExecutionTaskProgress :progress="message.executionProgress" :session-id="sessionId" :interrupted="message.executionProgress.status === 'running'" @reading-interaction="emit('readingInteraction')" />
    </article>
  </div>
</template>

<style scoped>
.message-row { display: flex; align-items: flex-start; gap: 9px; min-width: 0; }
.message-row--user { flex-direction: row-reverse; }
.message-row--user > .message-row__avatar { display: none; }
.message-row--assistant > .message-row__avatar { width: 18px; height: 18px; margin-top: 2px; }
.message-row--thinking { display: grid; grid-template-columns: 18px minmax(0, 1fr); align-items: center; }
.message-row__progress { grid-column: 2; margin: 0; }
.assistant-thinking-note { color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.6; }
.message-row--assistant.message-row--thinking > .message-row__avatar { margin-top: 0; }
.subject-choices { margin-top: 14px; padding-top: 12px; border-top: var(--border-width) solid var(--c-border); }
.subject-choices button { margin: 0 8px 8px 0; padding: 7px 12px; max-width: 100%; overflow-wrap: anywhere; border: var(--border-width) solid var(--c-border); border-radius: 16px; background: var(--c-surface); color: var(--c-brand-link); font: inherit; cursor: pointer; }
.subject-choices button:hover { border-color: var(--c-brand-link); }
.subject-choices button:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.subject-choices button:disabled { opacity: .5; cursor: wait; }
.subject-choices p { margin: 2px 0 0; font-size: var(--text-label); color: var(--c-text-sub); }
.message__interruption {
  padding: 10px 12px;
  border: 1px solid var(--c-danger);
  border-radius: 8px;
  color: var(--c-danger);
  background: var(--c-danger-bg);
}

.message__failure-help { margin-top: 12px; padding-top: 12px; border-top: var(--border-width) solid var(--c-border); color: var(--c-text-sub); font-size: var(--text-label); }
.message__failure-help button { border: 0; background: transparent; padding: 0; margin-inline-start: 0.75em; color: var(--c-brand-link); font: inherit; font-weight: var(--weight-semibold); cursor: pointer; }
.message__failure-help strong { color: var(--c-text); }
.message__failure-help p { margin: 6px 0; line-height: 1.65; }
.message__failure-help span { font-size: var(--text-caption); }
.message__stopped-label { color: var(--c-text-sub); }
.clarification-card { display: grid; gap: 8px; margin-top: 14px; padding-top: 12px; border-top: var(--border-width) solid var(--c-border); font-size: var(--text-body); overflow-wrap: anywhere; }
.clarification-card p { margin: 0; color: var(--c-text-sub); line-height: 1.65; }
.clarification-question summary { cursor: pointer; color: var(--c-text-sub); }
.clarification-question p { margin-top: 8px; white-space: pre-wrap; }
.clarification-card > button { justify-self: start; padding: 8px 12px; border: var(--border-width) solid var(--c-border); border-radius: 7px; background: var(--c-surface-2); color: var(--c-text); font: inherit; cursor: pointer; }
.clarification-card button:disabled { opacity: .5; cursor: not-allowed; }
.clarification-card button:focus-visible,.clarification-question summary:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }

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
  font-size: var(--text-label);
  cursor: pointer;
}
.assistant-thinking:hover { color: var(--c-brand-link); }
.assistant-thinking:focus-visible { outline: var(--focus-outline); outline-offset: 4px; }
.message__duration { color: var(--c-text-sub); font-size: var(--text-caption); font-variant-numeric: tabular-nums; white-space: nowrap; }
.message__processing { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; margin: 0 0 14px; border: 0; border-radius: 4px; padding: 0; background: transparent; color: var(--c-text-sub); font: inherit; font-size: var(--text-caption); cursor: pointer; }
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
  background: var(--c-brand-soft);
  padding: 12px 17px;
  font-size: var(--text-chat);
  line-height: var(--leading-reading);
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
  font-size: var(--text-caption);
}

.message__content {
  margin: 0;
  color: var(--c-text);
  font-size: var(--text-chat);
  line-height: var(--leading-reading);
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
  transition: opacity var(--motion-fast) ease;
}

.message__timestamp {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
  line-height: 24px;
  white-space: nowrap;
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

@media (hover: hover) and (pointer: fine) {
  .message__actions,
  .message :deep(.answer-footer__right) { opacity: 0; pointer-events: none; }
  .message:hover .message__actions,
  .message:has(:focus-visible) .message__actions,
  .message:hover :deep(.answer-footer__right),
  .message:has(:focus-visible) :deep(.answer-footer__right),
  .message :deep(.answer-footer__right:has([aria-expanded="true"])) { opacity: 1; pointer-events: auto; }
}

@media (prefers-reduced-motion: reduce) {
  .message__actions {
    transition: none;
  }
}
.message__downloads { list-style: none; padding: 0; margin: 12px 0; }
.message__downloads a { display: inline-block; padding: 6px 0; color: var(--c-brand-link); overflow-wrap: anywhere; }
.message__downloads a:focus-visible { outline: var(--focus-outline); outline-offset: 4px; }
</style>
