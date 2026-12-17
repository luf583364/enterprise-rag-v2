<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { BookOpen, Check, Copy, ThumbsDown, ThumbsUp } from "@lucide/vue";
import CitationBadges from "./CitationBadges.vue";
import RelatedConceptRow from "./RelatedConceptRow.vue";
import AppActionMenu from "./ui/AppActionMenu.vue";
import { citationPresentation, footerCitations } from "./delivery/citationPresentation";
import type { ChatMessage } from "@/stores/chat";
import type { SourceCitation } from "@/utils/citationSources";
import { groupCitationSources } from "@/utils/citationSources";
import { copyPlainText } from "@/utils/copyPlainText";
import { formatMessageTimestamp } from "@/utils/dateTime";
import { sessionsApi, SessionsApiError } from "@/api/sessions";
import type { MessageFeedback, FeedbackReason, FeedbackValue } from "@shared/message-feedback";
import AppSelect from "./ui/AppSelect.vue";
import { feedbackReasons } from "@/utils/feedbackReasons";

const props = defineProps<{
  message: ChatMessage;
  sessionId?: string;
  relatedConcepts?: { label: string; prompt: string }[];
  copyText?: () => string;
  reportMode?: boolean;
}>();
const emit = defineEmits<{
  openSource: [citation: SourceCitation];
  previewSource: [citation: SourceCitation | null];
  concept: [prompt: string];
  processing: [];
  reanalyze: [];
}>();
const ready = computed(() => props.message.status !== "streaming");
const citations = computed(() => {
  if (!ready.value) return [];
  const primary = props.message.answerView ? footerCitations(props.message.answerView)
    : props.message.deliveryDraft?.manifest.citations ?? props.message.citations;
  if (!props.message.shipmentFollowup) return primary;
  const known = new Set(primary.map(item => item.citation_id));
  return [...primary, ...props.message.citations.filter(item => !known.has(item.citation_id))];
});
const sourceProps = computed(() => props.message.answerView ? citationPresentation(props.message.answerView) : {});
const sources = computed(() => groupCitationSources(citations.value));
function openReportSources() {
  const only = citations.value.length === 1 && citations.value[0];
  if (only) emit("openSource", only);
  else emit("processing");
}
const concepts = computed(() => ready.value ? props.relatedConcepts ?? [] : []);
const canCopy = computed(() => ready.value && Boolean(props.message.content.trim() || props.message.answerView?.blocks.length
  || props.message.deliveryDraft?.blocks.some(block => block.body.trim() || block.metrics.length || block.rows.length || block.periods.length || block.whole)));
const canReanalyze = computed(() => {
  if (!ready.value) return false;
  if (props.message.attachmentAnalysisRequest) return true;
  const view = props.message.answerView;
  return view?.schema_version === "answer-view-model.v1" && view.citations.length > 0
    && view.citations.every(citation => citation.source_type === "temporary_attachment");
});
const timestamp = computed(() => props.message.createdAt ? formatMessageTimestamp(props.message.createdAt) : "");
const menuItems = computed(() => [
  { id: "processing", label: "查看处理详情" },
  ...(canReanalyze.value ? [{ id: "reanalyze", label: "重新分析" }] : []),
  ...(timestamp.value ? [{ id: "timestamp", label: timestamp.value, disabled: true, reason: "消息时间" }] : []),
]);
const feedback = ref<"like" | "dislike" | null>(null);
const savedFeedback = ref<MessageFeedback | null>(null);
const feedbackMode = ref<"local" | "loading" | "saved" | "unavailable">("local");
const feedbackBusy = ref(false);
const feedbackMessageId = ref("");
const feedbackReason = ref<FeedbackReason | "">("");
const feedbackCorrection = ref("");
const feedbackError = ref("");
const reasonOptions = [
  { value: "", label: "选择原因（可选）" }, ...Object.entries(feedbackReasons).map(([value, label]) => ({ value, label })),
];
let feedbackLoad = 0;
function applyFeedback(value: MessageFeedback | null): void {
  savedFeedback.value = value;
  feedback.value = value?.value === "like" || value?.value === "dislike" ? value.value : null;
  feedbackReason.value = value?.reason ?? "";
  feedbackCorrection.value = value?.correction ?? "";
}
watch(() => [props.sessionId, props.message.id, props.message.persistedMessageId, props.message.requestId, props.message.status], () => {
  void loadFeedback();
}, { immediate: true });
async function loadFeedback(): Promise<void> {
  const version = ++feedbackLoad;
  feedbackError.value = "";
  applyFeedback(null);
  feedbackMode.value = "local";
  if (!props.sessionId || !props.message.requestId || props.message.status !== "complete") return;
  feedbackMode.value = "loading";
  const sessionId = props.sessionId, requestId = props.message.requestId;
  try {
    let id = props.message.persistedMessageId;
    if (!id) {
      const messages = await sessionsApi.listMessages(sessionId);
      id = messages.find(m => m.role === "assistant" && m.request_id === requestId && m.delivery_status === "complete")?.message_id;
    }
    if (version !== feedbackLoad) return;
    if (!id) throw new Error("message unavailable");
    const state = await sessionsApi.feedback(sessionId, id);
    if (version !== feedbackLoad) return;
    feedbackMessageId.value = id;
    feedbackMode.value = state.enabled ? "saved" : "local";
    applyFeedback(state.feedback);
  } catch {
    if (version !== feedbackLoad) return;
    feedbackMode.value = "unavailable";
  }
}
const notice = ref("");
const copyState = ref<"idle" | "copied" | "error">("idle");
let copyTimer: ReturnType<typeof setTimeout> | undefined;
const left = ref<HTMLElement | null>(null);
const limit = ref(2);
watch(left, (element, _previous, onCleanup) => {
  if (!element || typeof ResizeObserver === "undefined") return;
  const observer = new ResizeObserver(([entry]) => {
    limit.value = entry.contentRect.width < 200 ? 0 : entry.contentRect.width < 340 ? 1 : 2;
  });
  observer.observe(element);
  onCleanup(() => observer.disconnect());
});
onBeforeUnmount(() => { clearTimeout(copyTimer); feedbackLoad++; });

async function copy(): Promise<void> {
  if (!canCopy.value) return;
  copyState.value = await copyPlainText(props.copyText ? props.copyText() : props.message.content) ? "copied" : "error";
  notice.value = copyState.value === "copied" ? "内容已复制" : "复制失败，请重试";
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => { copyState.value = "idle"; }, 1800);
}
async function mark(value: "like" | "dislike"): Promise<void> {
  if (feedbackBusy.value || feedbackMode.value === "loading") return;
  if (feedbackMode.value === "unavailable") {
    const version = feedbackLoad + 1;
    await loadFeedback();
    if (version !== feedbackLoad) return;
    if (feedbackMode.value === "unavailable") {
      feedbackError.value = "反馈服务暂不可用，本次评价未提交。";
      return;
    }
  }
  if (feedbackMode.value === "saved") {
    await submitFeedback(feedback.value === value ? "withdrawn" : value);
    return;
  }
  feedback.value = feedback.value === value ? null : value;
  notice.value = `${feedback.value === "like" ? "已标记赞同" : feedback.value === "dislike" ? "已标记反对" : "已撤销标记"}，仅本页有效，不会提交到后台。`;
}
async function submitFeedback(value: FeedbackValue): Promise<void> {
  if (!props.sessionId || feedbackBusy.value) return;
  const version = feedbackLoad;
  feedbackBusy.value = true;
  feedbackError.value = "";
  try {
    const state = await sessionsApi.saveFeedback(props.sessionId, feedbackMessageId.value, {
      expected_revision: savedFeedback.value?.revision ?? 0, value,
      reason: value === "dislike" ? feedbackReason.value || null : null,
      correction: value === "dislike" ? feedbackCorrection.value : "",
    });
    if (version !== feedbackLoad) return;
    applyFeedback(state.feedback);
    notice.value = value === "withdrawn" ? "反馈已撤销" : "反馈已保存";
  } catch (error) {
    if (version !== feedbackLoad) return;
    if (error instanceof SessionsApiError && error.status === 409) {
      const refreshedVersion = feedbackLoad + 1;
      await loadFeedback();
      if (feedbackLoad === refreshedVersion) feedbackError.value = "反馈已在其他页面更新，请核对后重试。";
    } else feedbackError.value = error instanceof SessionsApiError && error.status === 429
      ? "反馈过于频繁，请稍后再试。" : "反馈保存失败，请重试。";
  } finally { feedbackBusy.value = false; }
}
function selectAction(id: string): void {
  if (id === "processing") emit("processing");
  if (id === "reanalyze" && canReanalyze.value) emit("reanalyze");
}
</script>

<template>
  <footer v-if="ready" class="answer-footer" aria-label="回答来源与操作">
    <div v-if="citations.length || concepts.length" ref="left" class="answer-footer__left">
      <button
        v-if="reportMode && citations.length"
        class="report-source-trigger"
        type="button"
        :aria-label="sources.length === 1 ? `查看 1 项依据，${sources[0]?.title}` : `查看 ${sources.length} 项依据`"
        @click="openReportSources"
      >
        <BookOpen :size="14" aria-hidden="true" />
        <span v-if="sources.length === 1" :title="sources[0]?.title">{{ sources[0]?.title }}</span>
        <span v-else>查看 {{ sources.length }} 项依据</span>
      </button>
      <span v-else-if="citations.length" class="answer-footer__source-label">来源</span>
      <CitationBadges
        v-if="citations.length && !reportMode" :citations="citations" v-bind="sourceProps" :limit="limit"
        @open-source="emit('openSource', $event)" @preview-source="emit('previewSource', $event)"
      />
      <RelatedConceptRow
        v-if="concepts.length" :concepts="concepts" :limit="citations.length ? 0 : limit"
        @select="emit('concept', $event)"
      />
    </div>
    <div class="answer-footer__right" role="group" aria-label="回答操作">
      <button
        type="button" class="answer-footer__action" :disabled="!canCopy" aria-label="复制助手回答"
        :title="copyState === 'copied' ? '已复制' : copyState === 'error' ? '复制失败，请重试' : '复制回答'"
        :class="{ 'is-selected': copyState === 'copied' }" @click="copy"
      >
        <Check v-if="copyState === 'copied'" :size="15" aria-hidden="true" /><Copy v-else :size="15" aria-hidden="true" />
      </button>
      <button
        type="button" class="answer-footer__action" :aria-label="feedbackMode === 'local' ? '赞同（仅本页，不提交后台）' : '赞同回答'"
        :title="feedbackMode === 'local' ? '仅本页标记，再次点击撤销' : '赞同回答，再次点击撤销'" :aria-pressed="feedback === 'like'"
        :disabled="feedbackBusy || feedbackMode === 'loading'"
        :class="{ 'is-selected': feedback === 'like' }" @click="mark('like')"
      >
        <ThumbsUp :size="15" aria-hidden="true" />
      </button>
      <button
        type="button" class="answer-footer__action" :aria-label="feedbackMode === 'local' ? '反对（仅本页，不提交后台）' : '反馈回答问题'"
        :title="feedbackMode === 'local' ? '仅本页标记，再次点击撤销' : '反馈问题，再次点击撤销'" :aria-pressed="feedback === 'dislike'"
        :disabled="feedbackBusy || feedbackMode === 'loading'"
        :class="{ 'is-selected': feedback === 'dislike' }" @click="mark('dislike')"
      >
        <ThumbsDown :size="15" aria-hidden="true" />
      </button>
      <AppActionMenu :items="menuItems" label="更多回答操作" icon-only align="start" @select="selectAction" />
      <time v-if="timestamp" class="answer-footer__timestamp" :datetime="message.createdAt">{{ timestamp }}</time>
    </div>
    <details v-if="feedbackMode === 'saved' && feedback === 'dislike'" class="feedback-details">
      <summary>补充反馈（可选）</summary>
      <form @submit.prevent="submitFeedback('dislike')">
        <AppSelect v-model="feedbackReason" :options="reasonOptions" aria-label="反馈原因" />
        <textarea v-model="feedbackCorrection" maxlength="1000" rows="3" aria-label="纠错说明" placeholder="哪里需要改进？请勿填写密码或其他敏感信息。" />
        <small>说明最多保留90天，供人工复核，不会自动进入训练。</small>
        <button type="submit" class="btn" :disabled="feedbackBusy">保存说明</button>
      </form>
    </details>
    <p v-if="feedbackError" role="alert">{{ feedbackError }}</p>
    <p class="sr-only" role="status" aria-live="polite">{{ notice }}</p>
  </footer>
</template>

<style scoped>
.feedback-details { max-width: 520px; color: var(--c-text-sub); font-size: var(--text-caption); }
.feedback-details summary { cursor: pointer; }
.feedback-details form { display: grid; gap: 8px; margin-top: 8px; }
.feedback-details textarea { width: 100%; resize: vertical; }
.answer-footer { display: flex; flex-direction: column; align-items: stretch; gap: 10px; width: 100%; min-width: 0; margin-top: 15px; }
.answer-footer__left { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
.answer-footer__source-label { color: var(--c-text-sub); font-size: var(--text-caption); }
.answer-footer__left :deep(.citation-badges), .answer-footer__left :deep(.related-concepts) { flex: 1; flex-wrap: wrap; gap: 6px; margin: 0; min-width: 0; }
.answer-footer__left :deep(.source-capsule-anchor), .answer-footer__left :deep(.source-capsule) { max-width: 150px; flex-shrink: 0; }
.answer-footer__left :deep(.source-capsule) { padding-inline: 8px; }
.answer-footer__left :deep(.related-concepts .source-capsule) { background: var(--c-info-soft); color: color-mix(in srgb, var(--c-info) 80%, var(--c-text)); }
.answer-footer__left :deep(.source-capsule-anchor:has(.capsule-toggle.is-expanded)) { order: -1; }
.answer-footer__left :deep(.related-concepts > span:first-child) { white-space: nowrap; }
.answer-footer__right { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; transition: opacity var(--motion-fast) ease; }
.answer-footer__timestamp { margin-left: auto; color: var(--c-text-sub); font-size: var(--text-caption); font-variant-numeric: tabular-nums; }
.answer-footer__action, .answer-footer__right :deep(.action-menu__trigger) { display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; min-height: 28px; padding: 0; border: 0; border-radius: 5px; background: transparent; color: var(--c-text-sub); cursor: pointer; }
.answer-footer__action:hover:not(:disabled), .answer-footer__action.is-selected, .answer-footer__right :deep(.action-menu__trigger:hover) { color: var(--c-brand-link); }
.answer-footer__action:focus-visible, .answer-footer__right :deep(.action-menu__trigger:focus-visible) { outline: var(--focus-outline); outline-offset: -2px; }
.answer-footer__action:disabled { opacity: .45; cursor: default; }
.answer-footer__left :deep(.source-capsule:focus-visible) { outline-offset: -2px; }
.answer-footer__left :deep(.source-capsule) { border-radius: 6px; }
</style>
