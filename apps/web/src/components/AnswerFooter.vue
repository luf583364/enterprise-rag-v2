<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { Check, Copy, ThumbsDown, ThumbsUp } from "@lucide/vue";
import CitationBadges from "./CitationBadges.vue";
import RelatedConceptRow from "./RelatedConceptRow.vue";
import AppActionMenu from "./ui/AppActionMenu.vue";
import { citationPresentation, footerCitations } from "./delivery/citationPresentation";
import type { ChatMessage } from "@/stores/chat";
import type { SourceCitation } from "@/utils/citationSources";
import { copyPlainText } from "@/utils/copyPlainText";
import { formatMessageTimestamp } from "@/utils/dateTime";

const props = defineProps<{
  message: ChatMessage;
  relatedConcepts?: { label: string; prompt: string }[];
  copyText?: () => string;
}>();
const emit = defineEmits<{
  openSource: [citation: SourceCitation];
  previewSource: [citation: SourceCitation | null];
  concept: [prompt: string];
  processing: [];
  reanalyze: [];
}>();
const ready = computed(() => props.message.status !== "streaming");
const citations = computed(() => !ready.value ? [] : props.message.answerView
  ? footerCitations(props.message.answerView) : props.message.citations);
const sourceProps = computed(() => props.message.answerView ? citationPresentation(props.message.answerView) : {});
const concepts = computed(() => ready.value ? props.relatedConcepts ?? [] : []);
const canCopy = computed(() => ready.value && Boolean(props.message.content.trim() || props.message.answerView?.blocks.length));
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
onBeforeUnmount(() => clearTimeout(copyTimer));

async function copy(): Promise<void> {
  if (!canCopy.value) return;
  copyState.value = await copyPlainText(props.copyText ? props.copyText() : props.message.content) ? "copied" : "error";
  notice.value = copyState.value === "copied" ? "内容已复制" : "复制失败，请重试";
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => { copyState.value = "idle"; }, 1800);
}
function mark(value: "like" | "dislike"): void {
  feedback.value = feedback.value === value ? null : value;
  notice.value = `${feedback.value === "like" ? "已标记赞同" : feedback.value === "dislike" ? "已标记反对" : "已撤销标记"}，仅本页有效，不会提交到后台。`;
}
function selectAction(id: string): void {
  if (id === "processing") emit("processing");
  if (id === "reanalyze" && canReanalyze.value) emit("reanalyze");
}
</script>

<template>
  <footer v-if="ready" class="answer-footer" aria-label="回答来源与操作">
    <div v-if="citations.length || concepts.length" ref="left" class="answer-footer__left">
      <span v-if="citations.length" class="answer-footer__source-label">来源</span>
      <CitationBadges
        v-if="citations.length" :citations="citations" v-bind="sourceProps" :limit="limit"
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
        type="button" class="answer-footer__action" aria-label="赞同（仅本页，不提交后台）"
        title="赞同：仅本页标记，再次点击撤销，不会提交到后台" :aria-pressed="feedback === 'like'"
        :class="{ 'is-selected': feedback === 'like' }" @click="mark('like')"
      >
        <ThumbsUp :size="15" aria-hidden="true" />
      </button>
      <button
        type="button" class="answer-footer__action" aria-label="反对（仅本页，不提交后台）"
        title="反对：仅本页标记，再次点击撤销，不会提交到后台" :aria-pressed="feedback === 'dislike'"
        :class="{ 'is-selected': feedback === 'dislike' }" @click="mark('dislike')"
      >
        <ThumbsDown :size="15" aria-hidden="true" />
      </button>
      <AppActionMenu :items="menuItems" label="更多回答操作" icon-only align="start" @select="selectAction" />
      <time v-if="timestamp" class="answer-footer__timestamp" :datetime="message.createdAt">{{ timestamp }}</time>
    </div>
    <p class="sr-only" role="status" aria-live="polite">{{ notice }}</p>
  </footer>
</template>

<style scoped>
.answer-footer { display: flex; flex-direction: column; align-items: stretch; gap: 10px; width: 100%; min-width: 0; margin-top: 15px; }
.answer-footer__left { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
.answer-footer__source-label { color: var(--c-text-sub); font-size: var(--text-caption); }
.answer-footer__left :deep(.citation-badges), .answer-footer__left :deep(.related-concepts) { flex: 1; flex-wrap: wrap; gap: 6px; margin: 0; min-width: 0; }
.answer-footer__left :deep(.source-capsule-anchor), .answer-footer__left :deep(.source-capsule) { max-width: 150px; flex-shrink: 0; }
.answer-footer__left :deep(.source-capsule) { padding-inline: 8px; }
.answer-footer__left :deep(.related-concepts .source-capsule) { background: var(--c-info-soft); color: color-mix(in srgb, var(--c-info) 80%, var(--c-text)); }
.answer-footer__left :deep(.source-capsule-anchor:has(.capsule-toggle.is-expanded)) { order: -1; }
.answer-footer__left :deep(.related-concepts > span:first-child) { white-space: nowrap; }
.answer-footer__right { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
.answer-footer__timestamp { margin-left: auto; color: var(--c-text-sub); font-size: var(--text-caption); font-variant-numeric: tabular-nums; }
.answer-footer__action, .answer-footer__right :deep(.action-menu__trigger) { display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; min-height: 28px; padding: 0; border: 0; border-radius: 5px; background: transparent; color: var(--c-text-sub); cursor: pointer; }
.answer-footer__action:hover:not(:disabled), .answer-footer__action.is-selected, .answer-footer__right :deep(.action-menu__trigger:hover) { color: var(--c-brand-link); }
.answer-footer__action:focus-visible, .answer-footer__right :deep(.action-menu__trigger:focus-visible) { outline: var(--focus-outline); outline-offset: -2px; }
.answer-footer__action:disabled { opacity: .45; cursor: default; }
.answer-footer__left :deep(.source-capsule:focus-visible) { outline-offset: -2px; }
.answer-footer__left :deep(.source-capsule) { border-radius: 6px; }
@media (pointer: coarse) {
  .answer-footer__action, .answer-footer__right :deep(.action-menu__trigger), .answer-footer__left :deep(.source-capsule) { min-width: 44px; min-height: 44px; }
}
</style>
