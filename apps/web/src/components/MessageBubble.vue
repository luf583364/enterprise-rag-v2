<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from "vue";
import { Check, Copy } from "@lucide/vue";

import AnswerFooter from "@/components/AnswerFooter.vue";
import ExecutionTaskProgress from "@/components/ExecutionTaskProgress.vue";
import { activityRequestId } from "./dialogue/dialogueActivity";
import AssistantAvatar from "@/components/AssistantAvatar.vue";
import UserAvatar from "@/components/UserAvatar.vue";
import ThinkingOrb from "@/components/ThinkingOrb.vue";
import DynamicResultTable from "@/components/DynamicResultTable.vue";
import SafeMarkdownContent from "@/components/chat-home/SafeMarkdownContent.vue";
import MessageAttachments from "@/components/dialogue/MessageAttachments.vue";
import type { ChatAttachmentItem } from "@/types/chatAttachments";
import AnswerViewRenderer from "@/components/delivery/AnswerViewRenderer.vue";
import { answerStatusLabel } from "@/components/delivery/answerStatus";
import { ATTACHMENT_DEMAND_OUTPUT_CAPABILITY } from "@shared/answer-view-model";
import { isAttachmentView } from "@/components/delivery/blockRegistry";
import DeliveryDraftRenderer from "@/components/delivery/DeliveryDraftRenderer.vue";
import VerifiedSectionsRenderer from "@/components/delivery/VerifiedSectionsRenderer.vue";
import type { ChatMessage } from "@/stores/chat";
import type { SourceCitation as CitationItem } from "@/utils/citationSources";
import { copyPlainText } from "@/utils/copyPlainText";
import { formatElapsedTime, formatMessageTimestamp } from "@/utils/dateTime";
import { accessRecovery, CLIENT_STREAM_STOPPED, messageRecovery, refusedGoalCodes } from "@/utils/messageRecovery";
import { isRouteFailure } from "@/utils/chatHistory";
import { useStreamingText } from "@/composables/useStreamingText";
import { parseInlineMarkdown, parseSafeMarkdown } from "@/utils/safeMarkdown";
import type { IdentityUser } from "@/types/identity";

const BusinessMessageRenderer = defineAsyncComponent(
  () => import("@/components/business/BusinessMessageRenderer.vue"),
);

const props = defineProps<{
  message: ChatMessage;
  sessionId?: string;
  auditScope?: string;
  attachments?: ChatAttachmentItem[];
  user?: Pick<IdentityUser, "display_name" | "username"> | null;
  active?: boolean;
  reportMode?: boolean;
  relatedConcepts?: { label: string; prompt: string }[];
  submitting?: boolean;
}>();

const emit = defineEmits<{
  openCitationSource: [payload: { citation: CitationItem; message: ChatMessage }];
  previewCitationSource: [payload: { citation: CitationItem | null; message: ChatMessage }];
  openProcessing: [message: ChatMessage];
  businessPrompt: [message: string];
  reanalyzeAttachment: [message: ChatMessage];
  readingInteraction: [];
  textRevealed: [];
}>();

const expectsDeliveryView = computed(() => {
  const route = props.message.traceSnapshot?.route;
  return props.message.role === "assistant" && route?.reason === "multi_goal_delivery_v1"
    && route.flags.answer_view_expected !== false;
});
const { text: visibleContent, isRevealing } = useStreamingText(() => props.message,
  () => Boolean(props.active && props.message.role === "assistant" && !expectsDeliveryView.value &&
    !props.message.deliveryDraft && !props.message.verifiedSections?.length &&
    (!["analytics", "lookup"].includes(props.message.business?.kind ?? "") ||
      props.message.answerView?.blocks.some(block => block.kind === "summary"))));
watch(visibleContent, () => { if (props.active) emit("textRevealed"); }, { flush: "post" });

const copyState = ref<"idle" | "copied" | "error">("idle");
const answerRenderer = ref<InstanceType<typeof AnswerViewRenderer> | null>(null);
const draftRenderer = ref<InstanceType<typeof DeliveryDraftRenderer> | null>(null);
const draftRevealing = ref(false);
const sectionsRevealing = ref(false);
watch(() => [props.message.id, props.message.status] as const, ([id, status], [previousId]) => {
  if (id !== previousId || status === "error") sectionsRevealing.value = false;
});
const useFinalReading = computed(() => {
  const view = props.message.answerView;
  return !draftRevealing.value && props.message.status === "complete" &&
    (isAttachmentView(view) || view?.capabilities.some(c => c.capability_id === ATTACHMENT_DEMAND_OUTPUT_CAPABILITY && c.enabled));
});

function answerCopyText(): string {
  const rendered = answerRenderer.value?.copyText() ?? draftRenderer.value?.copyText();
  const text = rendered === undefined ? props.message.content
    : [rendered, props.message.shipmentFollowup].filter(Boolean).join("\n\n");
  if (props.message.status !== "error") return text;
  const status = props.message.answerView?.status;
  if (transportInterrupted.value && !status) return `${text}\n\n连接中断，结果待确认；以上为已收到的内容。`.trim();
  return status ? `${text}\n\n${{ ready: transportInterrupted.value ? "结果已完成，但连接已中断。" : "已接收的核验结果已保留，本次任务未完成。", partial: "部分交付，请注意结果中的限制。", failed: "交付失败。", refused: "当前请求已拒绝。" }[status]}`
    : `${text}\n\n本次回答未完成，内容可能不完整。`;
}
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

const awaitingClarification = computed(() => props.message.traceSnapshot?.route?.route === "clarify"
  && !isRouteFailure(props.message.traceSnapshot?.route));
const clarificationDisplayRef = computed(() => {
  const question = props.message.traceSnapshot?.route?.clarification;
  return question?.metric_choice_ref ?? question?.proposal_ref;
});
const activityRequest = computed(() => activityRequestId(props.message));
const retrieval = computed(() => activityRequest.value && props.message.traceSnapshot?.requestId === activityRequest.value
  ? props.message.traceSnapshot.retrieval : null);
const hasProgress = computed(() => Boolean(props.message.executionProgress || props.message.supervisorPlan || props.message.supervisorState || retrieval.value));
const isProcessing = computed(() => props.active && props.message.role === "assistant"
  && props.message.status === "streaming" && !props.message.answerView && !awaitingClarification.value
  && (!props.message.executionProgress || props.message.executionProgress.status === "running"));
const isThinking = computed(
  () =>
    isProcessing.value &&
    !hasProgress.value &&
    !hasRenderableContent.value &&
    !props.message.table &&
    !props.message.deliveryDraft && !props.message.verifiedSections?.length &&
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
    label: isProcessing.value ? formatElapsedTime(milliseconds)
      : `用时 ${formatElapsedTime(milliseconds)}`,
    title: measured ? "服务端记录的本次处理时间" : "本页计时的本次处理时间",
  };
});
const hasRenderableContent = computed(() => props.message.content.trim().length > 0
  && !(props.active && expectsDeliveryView.value && props.message.status === "streaming"));
const canCopy = computed(
  () => hasRenderableContent.value && props.message.status !== "streaming" && !isRevealing.value,
);
const messageTimestamp = computed(() =>
  props.message.createdAt && !(props.reportMode && props.message.role === "assistant" &&
    (props.message.status === "streaming" || isRevealing.value))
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
const rendersAnswerView = computed(() => Boolean(props.message.answerView) && !isRevealing.value
  && (!sectionsRevealing.value || props.message.status === "error"));
const additionalAgentFiles = computed(() => {
  const { message, sessionId } = props;
  const manifest = message.agentFiles;
  if (message.role !== "assistant" || !manifest || sessionId !== manifest.session_id) return [];
  if (rendersAnswerView.value || message.deliveryDraft || message.officeSkillRun ||
      usesBusinessRenderer.value || message.status === "streaming") return manifest.files;
  const inlineUrls = new Set(parseSafeMarkdown(visibleContent.value).flatMap(block =>
    block.type === "paragraph"
      ? parseInlineMarkdown(block.text).flatMap(token => token.type === "link" ? [token.href] : [])
      : [],
  ));
  return manifest.files.filter(file => !inlineUrls.has(file.url));
});
const locallyStopped = computed(() => props.message.business?.diagnostics.error_code === CLIENT_STREAM_STOPPED);
const transportInterrupted = computed(() => ["stream_timeout", "stream_incomplete"].includes(
  props.message.transportError ?? props.message.business?.diagnostics.error_code ?? ""));
const deliveryFailureLabel = computed(() => props.message.answerView?.status === "refused" ? "已拒绝"
  : props.message.answerView?.status === "failed" ? "交付失败" : null);
const writing = computed(() => props.reportMode && !hasProgress.value && !props.message.deliveryDraft &&
  !props.message.verifiedSections?.length && hasRenderableContent.value &&
  (isRevealing.value || isProcessing.value));
const processingLabel = computed(() => {
  if (locallyStopped.value) return "输出已停止";
  if (writing.value) return isProcessing.value ? "正在回答" : "正在显示回答";
  if (props.message.answerView) return answerStatusLabel(props.message.answerView.status, props.message.answerView.reason_codes);
  if (props.message.status === "error") return transportInterrupted.value ? "结果待确认" : deliveryFailureLabel.value ?? "回答未完成";
  if (awaitingClarification.value) return "等待补充条件";
  if (isProcessing.value) return thinkingLabel.value;
  if (deliveryFailureLabel.value) return deliveryFailureLabel.value;
  return props.message.status === "complete" ? "回答已完成" : "状态待确认";
});
const completedSuccessfully = computed(() => props.message.status === "complete"
  && !writing.value && !locallyStopped.value && !awaitingClarification.value
  && (!props.message.answerView || props.message.answerView.status === "ready"));
const reasonCodes = computed(() => {
  const message = props.message;
  const route = message.traceSnapshot?.route;
  const reasons = route?.flags.reason_codes;
  return [message.transportError, ...refusedGoalCodes(message.supervisorState ?? message.executionProgress?.supervisor_state),
    message.errorCode, message.business?.diagnostics.error_code, route?.reason,
    ...(Array.isArray(reasons) ? reasons : []), ...(message.answerView?.reason_codes ?? [])]
    .filter((code): code is string => typeof code === "string");
});
const userAccessIssue = computed(() => props.message.role === "user" && props.message.status === "error"
  ? accessRecovery(undefined, reasonCodes.value) : undefined);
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
  if (transportInterrupted.value && message.answerView && !deliveryFailureLabel.value) return {
    title: "连接已中断",
    hint: `已接收的结果已保留。${message.answerView.status === "ready" ? "回答已完成；刷新会话可确认任务最终状态。" : "当前为部分交付，请注意正文中的限制。"}`,
  };
  return messageRecovery(status, reasonCodes.value);
});
const deliveryDetails = computed(() => props.reportMode && deliveryFailureLabel.value && rendersAnswerView.value
  && props.message.answerView?.blocks.some(block => block.kind === "refusal" || block.kind === "limitations"));
const compactRecovery = computed(() => props.reportMode && hasRenderableContent.value &&
  !rendersAnswerView.value && !props.message.deliveryDraft && recovery.value && "generic" in recovery.value);
const showProcessing = computed(() => {
  if (props.message.role !== "assistant" || props.message.officeSkillRun || hasProgress.value) return false;
  if (!props.reportMode) return Boolean(processingDuration.value);
  if (completedSuccessfully.value && props.message.traceSnapshot?.route?.route === "chat"
    && !props.message.answerView && !props.message.citations.length) return false;
  if (recovery.value && !props.message.answerView) return false;
  // Verified sections already announce their own waiting and typing states.
  return !props.message.verifiedSections?.length || !(isProcessing.value || sectionsRevealing.value);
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
      <span :class="{ 'sr-only': reportMode }">DHE 助手</span>
      <span v-if="!message.executionProgress && message.status === 'error' && !recovery"
        :class="[locallyStopped ? 'message__stopped-label' : 'message__error-label', { 'sr-only': reportMode && locallyStopped }]">{{ locallyStopped ? '已停止' : deliveryFailureLabel ?? '处理失败' }}</span>
      <span v-else-if="!reportMode && !message.executionProgress && isProcessing">正在生成</span>
    </header>
    <MessageAttachments v-if="message.role === 'user' && sessionId && message.attachmentRefs?.length"
      :session-id="sessionId" :refs="message.attachmentRefs" :items="attachments ?? []" />

    <button
      v-if="showProcessing"
      type="button"
      class="message__processing"
      :data-writing="writing || undefined"
      :data-settled="reportMode && message.status !== 'streaming' || undefined"
      :title="reportMode ? [processingLabel, processingDuration?.label, messageTimestamp].filter(Boolean).join(' · ') : undefined"
      @click="emit('openProcessing', message)"
    >
      <ThinkingOrb v-if="isProcessing" :state="writing ? 'composing' : thinkingOrbState" :size="20" />
      <Check v-else-if="reportMode && completedSuccessfully" :size="15" aria-hidden="true" />
      <span v-if="reportMode && completedSuccessfully" class="sr-only">{{ processingLabel }}</span>
      <span>{{ reportMode ? (completedSuccessfully || locallyStopped ? '处理详情' : processingLabel) : '查看处理过程' }}</span>
      <span v-if="processingDuration" class="message__duration" :title="processingDuration.title">{{ processingDuration.label }}</span>
    </button>

    <ExecutionTaskProgress
      v-if="message.role === 'assistant' && hasProgress"
      :data-settled="reportMode && message.status !== 'streaming' || undefined"
      :compact="reportMode"
      @open-record="emit('openProcessing', message)"
      :progress="message.executionProgress"
      :supervisor-plan="message.supervisorPlan"
      :supervisor-state="message.supervisorState"
      :answer-view="message.answerView"
      :result-status="message.answerView?.status"
      :result-reasons="message.answerView?.reason_codes"
      :session-id="sessionId"
      :request-id="activityRequest"
      :audit-scope="auditScope"
      :retrieval="retrieval"
      :streaming="isProcessing"
      @reading-interaction="emit('readingInteraction')"
      :interrupted="message.status === 'error' || (!isProcessing && !awaitingClarification && message.executionProgress?.status === 'running')"
      :awaiting-input="awaitingClarification"
      :fallback-elapsed-ms="isProcessing ? observedElapsedMs : message.traceSnapshot?.latencyMs ?? observedElapsedMs"
      :activity="isProcessing ? thinkingOrbState : undefined"
    />

    <p v-if="message.officeSkillRun && sessionId === message.officeSkillRun.session_id">
      历史办公任务 · 此功能已停用
    </p>
      <p
        v-if="message.role === 'assistant' && awaitingClarification && clarificationDisplayRef && message.status === 'complete' && hasRenderableContent"
        :data-proposal-ref="clarificationDisplayRef"
        :data-proposal-message="message.id"
      >
        {{ message.content }}
      </p>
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
      v-else-if="(message.status === 'streaming' || sectionsRevealing) && message.verifiedSections?.length && message.status !== 'error'"
      :sections="message.verifiedSections"
      :active="isProcessing"
      @revealing="sectionsRevealing = $event"
      @text-revealed="emit('textRevealed')"
      @open-source="emit('openCitationSource', { citation: $event, message })"
    />
    <BusinessMessageRenderer
      v-else-if="usesBusinessRenderer && message.business && message.status !== 'streaming'"
      :payload="message.business"
      :reason-codes="reasonCodes"
      :report-mode="reportMode"
      @prompt="emit('businessPrompt', $event)"
    />

    <SafeMarkdownContent v-else-if="hasRenderableContent" :content="visibleContent" :streaming="message.status === 'streaming' || isRevealing" />
    <SafeMarkdownContent v-if="rendersAnswerView && message.shipmentFollowup" :content="message.shipmentFollowup" />
    <ul v-if="additionalAgentFiles.length"
      class="message__downloads" aria-label="生成的文件">
      <li v-for="file in additionalAgentFiles" :key="file.artifact_id">
        <a :href="file.url" :download="file.filename">下载 {{ file.filename }}</a>
      </li>
    </ul>
    <p
      v-if="!hasRenderableContent && !recovery && !rendersAnswerView && !usesBusinessRenderer && !message.table && !message.deliveryDraft && !message.officeSkillRun && message.status !== 'streaming'"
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

      <div
        v-if="message.role === 'user' && (message.status === 'error' || (message.status === 'streaming' && !submitting))"
        class="message__failure-help" role="status"
      >
        <div>
          <strong>{{ userAccessIssue?.title ?? (message.status === 'error' ? '这条提问未完成' : '这条提问的状态尚待确认') }}</strong>
          <p>{{ userAccessIssue?.hint ?? (message.status === 'error' && !transportInterrupted ? '你可以继续提问，也可以重新发送这条问题。' : '请刷新会话查看结果，避免重复发送。') }}</p>
        </div>
      </div>
      <details v-if="recovery && deliveryDetails" class="message__failure-help delivery-details" @toggle="emit('readingInteraction')">
        <summary>查看详情</summary>
        <p>{{ recovery.hint }}</p>
        <p>请求编号 {{ message.answerView?.request_id }}
          <button type="button" @click="emit('openProcessing', message)">查看处理详情</button>
        </p>
      </details>
      <details v-else-if="recovery && compactRecovery" class="message__failure-help" @toggle="emit('readingInteraction')">
        <summary>{{ recovery.title }}</summary>
        <p>{{ recovery.hint }}
          <button type="button" @click="emit('openProcessing', message)">查看处理详情</button>
        </p>
      </details>
      <div v-else-if="recovery" class="message__failure-help" :role="message.status === 'error' ? 'alert' : 'status'">
        <strong>{{ recovery.title }}</strong>
        <p>{{ recovery.hint }}
          <button type="button" @click="emit('openProcessing', message)">查看处理详情</button>
        </p>
      </div>

    <AnswerFooter v-if="message.role === 'assistant' && !message.officeSkillRun && message.status !== 'streaming' && !isRevealing && !sectionsRevealing && (useFinalReading || !draftRevealing)" :message="message" :session-id="sessionId" :related-concepts="relatedConcepts" :report-mode="reportMode"
      :copy-text="answerCopyText"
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
      <ExecutionTaskProgress :progress="message.executionProgress" :session-id="sessionId" :request-id="activityRequest"
        :audit-scope="auditScope" :interrupted="message.executionProgress.status === 'running'" @reading-interaction="emit('readingInteraction')" />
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
.message__failure-help { margin-top: 12px; padding-top: 12px; border-top: var(--border-width) solid var(--c-border); color: var(--c-text-sub); font-size: var(--text-label); }
.message__failure-help button { border: 0; background: transparent; padding: 0; margin-inline-start: 0.75em; color: var(--c-brand-link); font: inherit; font-weight: var(--weight-semibold); cursor: pointer; }
.message__failure-help strong { color: var(--c-text); }
.message__failure-help p { margin: 6px 0; line-height: 1.65; }
.message__failure-help span { font-size: var(--text-caption); }
.message__stopped-label { color: var(--c-text-sub); }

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
  width: fit-content;
  max-width: min(70%, 640px);
}

.message--user :deep(.safe-markdown) {
  box-sizing: border-box;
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

.message--assistant :deep(.safe-markdown p) {
  text-align: justify;
  text-align-last: start;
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
