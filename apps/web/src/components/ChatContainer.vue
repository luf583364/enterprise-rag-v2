<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

import MessageBubble from "@/components/MessageBubble.vue";
import type { ChatMessage } from "@/stores/chat";
import type { SourceCitation as CitationItem } from "@/utils/citationSources";

const props = withDefaults(
  defineProps<{
    messages: ChatMessage[];
    showConversationNavigator?: boolean;
  }>(),
  {
    showConversationNavigator: false,
  },
);

const emit = defineEmits<{
  openCitationSource: [payload: { citation: CitationItem; message: ChatMessage }];
  previewCitationSource: [payload: { citation: CitationItem | null; message: ChatMessage }];
  openProcessing: [message: ChatMessage];
  businessPrompt: [message: string];
  reanalyzeAttachment: [message: ChatMessage];
}>();

const scrollRef = ref<HTMLElement | null>(null);
const bottomAnchorRef = ref<HTMLElement | null>(null);
const shouldStickToBottom = ref(true);
const showScrollBottomButton = ref(false);
const navigatorStyle = ref<Record<string, string>>({});
const navigatorAvailable = ref(false);
const previewMessageId = ref<string | null>(null);
const navigatorPointerActive = ref(false);
const navigatorRevealed = ref(false);
const navigatorRef = ref<HTMLElement | null>(null);
const BOTTOM_THRESHOLD = 120;
const NAVIGATOR_SNAP_RADIUS = 32;
const NAVIGATOR_AUTO_HIDE_THRESHOLD = 12;
const NAVIGATOR_REVEAL_MS = 1400;
let previousMessageCount = props.messages.length;
let navigatorResizeObserver: ResizeObserver | null = null;
let navigatorRevealTimer: number | null = null;
const messageElements = new Map<string, HTMLElement>();

const navigatorEntries = computed(() => {
  const userMessages = props.messages.filter((message) => message.role === "user");
  const total = Math.max(userMessages.length - 1, 1);
  const span = Math.min(74, Math.max(0, (userMessages.length - 1) * 9));
  const start = 50 - span / 2;
  return userMessages.map((message, index) => ({
    id: message.id,
    label: "用户消息",
    preview: previewText(message),
    role: message.role,
    position: `${start + (index / total) * span}%`,
  }));
});
const showConversationNavigator = computed(
  () =>
    props.showConversationNavigator
    && navigatorAvailable.value
    && navigatorEntries.value.length > 0,
);
const navigatorIsCrowded = computed(
  () => navigatorEntries.value.length > NAVIGATOR_AUTO_HIDE_THRESHOLD,
);
const previewEntry = computed(
  () => navigatorEntries.value.find((entry) => entry.id === previewMessageId.value) ?? null,
);
const previewStyle = computed(() => {
  const entry = previewEntry.value;
  return entry ? { top: `calc(${entry.position} - 28px)` } : {};
});
onMounted(() => {
  void scrollToBottomIfNeeded(true);
  window.addEventListener("resize", updateNavigatorPosition);
  if (scrollRef.value && typeof ResizeObserver !== "undefined") {
    navigatorResizeObserver = new ResizeObserver(updateNavigatorPosition);
    navigatorResizeObserver.observe(scrollRef.value);
  }
  updateNavigatorPosition();
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", updateNavigatorPosition);
  navigatorResizeObserver?.disconnect();
  navigatorResizeObserver = null;
  clearNavigatorRevealTimer();
  messageElements.clear();
});

function updateScrollState(): void {
  const el = scrollRef.value;
  if (!el) return;
  const scrollableHeight = Math.max(el.scrollHeight - el.clientHeight, 0);
  const distanceToBottom = scrollableHeight - el.scrollTop;
  shouldStickToBottom.value = distanceToBottom < BOTTOM_THRESHOLD;
  showScrollBottomButton.value = !shouldStickToBottom.value;
}

function onScroll(): void {
  updateScrollState();
}

function clearNavigatorRevealTimer(): void {
  if (navigatorRevealTimer !== null) {
    window.clearTimeout(navigatorRevealTimer);
    navigatorRevealTimer = null;
  }
}

function revealNavigator(holdWhilePointerActive = false): void {
  if (!navigatorIsCrowded.value) return;
  navigatorRevealed.value = true;
  clearNavigatorRevealTimer();
  if (holdWhilePointerActive) return;
  navigatorRevealTimer = window.setTimeout(() => {
    if (!navigatorPointerActive.value && !navigatorRef.value?.contains(document.activeElement)) {
      navigatorRevealed.value = false;
      previewMessageId.value = null;
    }
  }, NAVIGATOR_REVEAL_MS);
}

function hideNavigatorWhenIdle(): void {
  navigatorPointerActive.value = false;
  previewMessageId.value = null;
  if (!navigatorIsCrowded.value) return;
  clearNavigatorRevealTimer();
  navigatorRevealTimer = window.setTimeout(() => {
    if (!navigatorRef.value?.contains(document.activeElement)) {
      navigatorRevealed.value = false;
      previewMessageId.value = null;
    }
  }, NAVIGATOR_REVEAL_MS);
}

function onNavigatorFocusOut(): void {
  window.setTimeout(() => {
    if (!navigatorRef.value?.contains(document.activeElement)) {
      hideNavigatorWhenIdle();
    }
  });
}

function revealNavigatorFromWheel(): void {
  revealNavigator();
}

function updateNavigatorPosition(): void {
  const el = scrollRef.value;
  if (!el) return;
  navigatorAvailable.value = el.clientWidth >= 1180;
  if (!navigatorAvailable.value) return;
  const rect = el.getBoundingClientRect();
  const height = Math.max(190, Math.min(420, Math.round(rect.height * 0.6)));
  navigatorStyle.value = {
    top: `${Math.round(rect.top + (rect.height - height) / 2)}px`,
    left: `${Math.round(rect.left + 16)}px`,
    height: `${height}px`,
  };
  updateScrollState();
}

function setMessageElement(messageId: string, element: Element | null): void {
  if (element instanceof HTMLElement) {
    messageElements.set(messageId, element);
  } else {
    messageElements.delete(messageId);
  }
}

function navigateToMessage(messageId: string): void {
  const scrollContainer = scrollRef.value;
  const target = messageElements.get(messageId);
  if (!scrollContainer || !target) return;
  const offset = target.getBoundingClientRect().top
    - scrollContainer.getBoundingClientRect().top
    + scrollContainer.scrollTop;
  scrollContainer.scrollTo({
    top: Math.max(0, offset - scrollContainer.clientHeight * 0.28),
    behavior: "smooth",
  });
}

function previewNearestNavigatorEntry(event: PointerEvent): void {
  revealNavigator(true);
  const navigator = event.currentTarget as HTMLElement;
  const rect = navigator.getBoundingClientRect();
  const pointerY = event.clientY - rect.top;
  let nearestId: string | null = null;
  let nearestDistance = Number.POSITIVE_INFINITY;

  for (const entry of navigatorEntries.value) {
    const markY = rect.height * Number.parseFloat(entry.position) / 100;
    const distance = Math.abs(pointerY - markY);
    if (distance < nearestDistance) {
      nearestDistance = distance;
      nearestId = entry.id;
    }
  }

  previewMessageId.value = nearestDistance <= NAVIGATOR_SNAP_RADIUS ? nearestId : null;
}

function navigateToPreviewedMessage(): void {
  if (previewEntry.value) navigateToMessage(previewEntry.value.id);
}

function previewText(message: ChatMessage): string {
  const text = message.content.replace(/\s+/g, " ").trim();
  if (!text) return message.role === "assistant" ? "正在生成回答…" : "用户消息";
  return text.length > 72 ? `${text.slice(0, 72)}…` : text;
}

watch(
  () => props.messages.length,
  async (nextCount) => {
    const forceScroll = nextCount > previousMessageCount;
    previousMessageCount = nextCount;
    await scrollToBottomIfNeeded(forceScroll);
  },
);

watch(
  navigatorIsCrowded,
  (crowded) => {
    clearNavigatorRevealTimer();
    navigatorRevealed.value = !crowded;
    if (!crowded) previewMessageId.value = null;
  },
  { immediate: true },
);

// A session switch replaces the messages array.  Its message count may be
// smaller than the previously viewed session, so the length watcher above
// must not decide whether the new conversation opens at its latest message.
watch(
  () => props.messages,
  async () => {
    previousMessageCount = props.messages.length;
    await scrollToBottomIfNeeded(true);
  },
);

watch(
  () =>
    props.messages
      .map((message) => {
        const citationLength = Array.isArray(message.citations) ? message.citations.length : 0;
        return `${message.id}:${message.status}:${message.content.length}:${citationLength}:${message.table ? 1 : 0}`;
      })
      .join("|"),
  async () => {
    await scrollToBottomIfNeeded();
  },
);

async function scrollToBottomIfNeeded(force = false): Promise<void> {
  await nextTick();
  if (!force && !shouldStickToBottom.value) {
    updateScrollState();
    return;
  }
  scrollToBottom(force ? "auto" : "smooth");
}

function scrollToBottom(behavior: ScrollBehavior = "smooth"): void {
  const scrollContainer = scrollRef.value;
  if (scrollContainer) {
    scrollContainer.scrollTo({ top: scrollContainer.scrollHeight, behavior });
  } else {
    bottomAnchorRef.value?.scrollIntoView({ behavior, block: "end" });
  }
  shouldStickToBottom.value = true;
  showScrollBottomButton.value = false;
}
</script>

<template>
  <section
    ref="scrollRef"
    class="chat-scroll"
    @scroll="onScroll"
    @wheel.passive="revealNavigatorFromWheel"
  >
    <aside
      v-if="showConversationNavigator"
      ref="navigatorRef"
      class="conversation-navigator"
      :class="{
        'is-crowded': navigatorIsCrowded,
        'is-revealed': navigatorRevealed,
      }"
      :style="navigatorStyle"
      aria-label="对话预览导航"
      @click.self="navigateToPreviewedMessage"
      @pointerenter="() => { navigatorPointerActive = true; revealNavigator(true); }"
      @pointerleave="hideNavigatorWhenIdle"
      @pointermove="previewNearestNavigatorEntry"
      @focusin="revealNavigator(true)"
      @focusout="onNavigatorFocusOut"
    >
      <button
        v-for="entry in navigatorEntries"
        :key="entry.id"
        type="button"
        class="conversation-navigator__mark"
        :class="[`is-${entry.role}`, { 'is-previewed': previewMessageId === entry.id }]"
        :style="{ top: entry.position }"
        :aria-label="`跳转到${entry.label}：${entry.preview}`"
        @click="navigateToMessage(entry.id)"
        @focus="previewMessageId = entry.id"
        @blur="previewMessageId = null"
        @mouseenter="previewMessageId = entry.id"
      />
      <div
        v-if="previewEntry"
        class="conversation-navigator__preview"
        :style="previewStyle"
        role="tooltip"
      >
        <strong>{{ previewEntry.label }}</strong>
        <span>{{ previewEntry.preview }}</span>
      </div>
    </aside>
    <div class="message-list">
      <div
        v-for="message in messages"
        :key="message.id"
        :ref="(element) => setMessageElement(message.id, element as Element | null)"
        class="message-anchor"
      >
        <MessageBubble
          :message="message"
          @open-citation-source="emit('openCitationSource', $event)"
          @preview-citation-source="emit('previewCitationSource', $event)"
          @open-processing="emit('openProcessing', $event)"
          @business-prompt="emit('businessPrompt', $event)"
          @reanalyze-attachment="emit('reanalyzeAttachment', $event)"
        />
      </div>
    </div>
    <div ref="bottomAnchorRef" class="scroll-anchor" aria-hidden="true" />
    <button
      v-if="showScrollBottomButton"
      type="button"
      class="scroll-bottom-btn"
      @click="scrollToBottom('smooth')"
    >
      到底部
    </button>
  </section>
</template>

<style scoped>
.chat-scroll {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  background: transparent;
}

.message-list {
  display: grid;
  gap: 16px;
  width: min(calc(100% - 2 * var(--workspace-pad-x)), var(--chat-content-width));
  margin: 0 auto;
  padding: 14px 0 24px;
}

.message-anchor {
  min-width: 0;
}

.conversation-navigator {
  position: fixed;
  z-index: 8;
  width: 22px;
  opacity: 0.38;
  cursor: pointer;
  transition: opacity var(--motion-standard) ease;
}

.conversation-navigator:hover,
.conversation-navigator:focus-within,
.conversation-navigator.is-crowded.is-revealed {
  opacity: 1;
}

.conversation-navigator.is-crowded:not(.is-revealed) {
  opacity: 0;
}

.conversation-navigator__mark {
  position: absolute;
  right: 0;
  left: 0;
  height: 22px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  cursor: pointer;
  transform: translateY(-50%);
}

.conversation-navigator__mark::before {
  content: "";
  position: absolute;
  top: 50%;
  right: 7px;
  left: 7px;
  height: 1px;
  border-radius: 2px;
  background: rgba(74, 81, 75, 0.56);
  transform: translateY(-50%);
  transition:
    inset var(--motion-fast) ease,
    height var(--motion-fast) ease,
    background var(--motion-fast) ease,
    opacity var(--motion-fast) ease;
}

.conversation-navigator__mark:hover,
.conversation-navigator__mark.is-previewed,
.conversation-navigator__mark:focus-visible {
  outline: 0;
}

.conversation-navigator__mark:hover::before,
.conversation-navigator__mark.is-previewed::before,
.conversation-navigator__mark:focus-visible::before {
  right: 1px;
  left: 1px;
  height: 3px;
  background: var(--c-brand-link);
}

.conversation-navigator__preview {
  position: absolute;
  left: calc(100% + 16px);
  z-index: 1;
  display: grid;
  gap: 4px;
  width: 208px;
  border: 1px solid rgba(31, 35, 32, 0.08);
  border-radius: 10px;
  background: var(--c-surface-soft);
  box-shadow: 0 8px 18px rgba(36, 35, 31, 0.1);
  padding: 9px 10px;
  pointer-events: none;
}

.conversation-navigator__preview strong {
  color: var(--c-brand-link);
  font-size: 11px;
}

.conversation-navigator__preview span {
  display: -webkit-box;
  overflow: hidden;
  color: var(--c-text-sub);
  font-size: 12px;
  line-height: 1.5;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

@media (prefers-reduced-motion: reduce) {
  .conversation-navigator,
  .conversation-navigator__mark,
  .conversation-navigator__mark::before {
    transition: none;
  }
}

.scroll-anchor {
  width: 100%;
  height: 1px;
}

.scroll-bottom-btn {
  position: sticky;
  left: calc(100% - 110px);
  bottom: 22px;
  z-index: 4;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 36px;
  margin: 0 24px 18px auto;
  border: 1px solid rgba(var(--c-brand-rgb), 0.2);
  border-radius: var(--r-pill);
  background: var(--c-surface-soft);
  color: var(--c-brand-link);
  box-shadow: 0 8px 22px rgba(36, 35, 31, 0.08);
  padding: 0 14px;
  font-size: 13px;
  font-weight: 700;
}

.scroll-bottom-btn:hover {
  background: var(--c-brand-soft);
}

@media (max-width: 900px) {
  .message-list {
    padding: 12px 12px 24px;
  }

  .scroll-bottom-btn {
    margin-right: 14px;
  }
}
</style>
