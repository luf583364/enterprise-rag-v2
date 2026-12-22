<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

import MessageBubble from "@/components/MessageBubble.vue";
import { createChatScrollMotion } from "./dialogue/chatScrollMotion";
import { activityAuditScope } from "./dialogue/dialogueActivity";
import { useAuthStore } from "@/stores/auth";
import type { ChatMessage } from "@/stores/chat";
import type { ChatAttachmentItem } from "@/types/chatAttachments";
import type { SourceCitation as CitationItem } from "@/utils/citationSources";

const props = withDefaults(
  defineProps<{
    messages: ChatMessage[];
    sessionId?: string;
    attachments?: ChatAttachmentItem[];
    showConversationNavigator?: boolean;
    submitting?: boolean;
    relatedConcepts?: Record<string, { label: string; prompt: string }[]>;
    reportMode?: boolean;
    readingPaused?: boolean;
    focusMessageId?: string;
  }>(),
  {
    sessionId: "",
    attachments: () => [],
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
const auth = useAuthStore();
const auditScope = computed(() => activityAuditScope(auth));
const activeAssistantId = ref<string | null>(null);
watch(
  () => [props.submitting, props.messages[props.messages.length - 1]?.id, props.messages[props.messages.length - 1]?.status] as const,
  ([running, id, status], previous) => {
    const latest = props.messages[props.messages.length - 1];
    if (running && latest?.role === "assistant" && status === "streaming") activeAssistantId.value = latest.id;
    // Keep a just-finished request long enough to show done, never activate restored pending history.
    else if ((running && !previous?.[0]) || id !== activeAssistantId.value || status !== "complete") activeAssistantId.value = null;
  },
  { immediate: true },
);
const bottomAnchorRef = ref<HTMLElement | null>(null);
const listRef = ref<HTMLElement | null>(null);
const motion = createChatScrollMotion();
let resize: ResizeObserver | undefined;
let layoutFrame = 0;
let pinnedQuestion = "";
const desktop = () => props.reportMode && typeof window !== "undefined" && window.matchMedia("(min-width: 900px)").matches;
const motionPreference = typeof window !== "undefined" ? window.matchMedia?.("(prefers-reduced-motion: reduce)") : undefined;
const reduced = () => motionPreference?.matches;
function onMotionPreferenceChange() {
  motion.stop();
  if (resize) scheduleLayout();
}
const readerPaused = ref(false);
const showScrollBottomButton = ref(false);
const navigatorRef = ref<HTMLElement | null>(null);
const navigatorPreview = ref<{ text: string; offset: number } | null>(null);
const activeMessageId = ref("");
const BOTTOM_THRESHOLD = 120;
let lastScrollTop = 0;
let previousMessageCount = props.messages.length;
const messageElements = new Map<string, HTMLElement>();
const navigatorEntries = computed(() => {
  const entries: { id: string; preview: string; children: { id: string; preview: string }[] }[] = [];
  props.messages.forEach((message, index) => {
    if (message.role !== "user") return;
    const previous = props.messages[index - 1];
    const answer = props.messages[index + 1];
    const context = answer?.role === "assistant" ? answer.traceSnapshot?.context : null;
    const continuation = previous?.role === "assistant" && previous.traceSnapshot?.route?.route === "clarify"
      && context?.inherits_previous_turn && ["clarify", "follow_up"].includes(context.dialogue_act);
    const entry = { id: message.id, preview: previewText(message) };
    // Only server-confirmed clarification continuations are grouped. History
    // without trace context stays separate rather than guessing from its text.
    if (continuation && entries.length) {
      entries[entries.length - 1].children.push({ ...entry, preview: `补充条件：${entry.preview}` });
    }
    else entries.push({ ...entry, children: [] });
  });
  return entries;
});
const navigatorMessages = computed(() => navigatorEntries.value.flatMap(entry => [entry, ...entry.children]));
const showConversationNavigator = computed(() => props.showConversationNavigator && navigatorEntries.value.length > 0);

onMounted(() => {
  if (props.reportMode && scrollRef.value && listRef.value && typeof ResizeObserver !== "undefined") {
    resize = new ResizeObserver(scheduleLayout);
    resize.observe(scrollRef.value);
    resize.observe(listRef.value);
  }
  void scrollToBottomIfNeeded(true);
  motionPreference?.addEventListener?.("change", onMotionPreferenceChange);
  document.addEventListener("selectionchange", onSelectionChange);
});
onBeforeUnmount(() => {
  resize?.disconnect();
  motionPreference?.removeEventListener?.("change", onMotionPreferenceChange);
  motion.stop();
  if (layoutFrame) cancelAnimationFrame(layoutFrame);
  messageElements.clear();
  document.removeEventListener("selectionchange", onSelectionChange);
});

function pauseFollowing(): void {
  motion.stop();
  readerPaused.value = true;
  const el = scrollRef.value;
  if (el) lastScrollTop = el.scrollTop;
  showScrollBottomButton.value = Boolean(el && el.scrollHeight - el.clientHeight - el.scrollTop >= BOTTOM_THRESHOLD);
}
function onWheel(event: WheelEvent): void {
  const el = scrollRef.value;
  if (!el || !event.deltaY || event.defaultPrevented || event.ctrlKey || event.metaKey ||
      event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
  // Leave nested previews, editors, dashboards and tables in control of their input.
  for (const node of event.composedPath()) {
    if (node === el) break;
    if (!(node instanceof HTMLElement)) continue;
    if (node.matches("textarea, input, select, [contenteditable=true], canvas") ||
        (node.scrollHeight > node.clientHeight && /auto|scroll/.test(getComputedStyle(node).overflowY))) return;
  }
  if (!desktop() || reduced() || !event.cancelable || (event.deltaMode === 0 && Math.abs(event.deltaY) < 4)) {
    motion.stop();
    if (event.deltaY < 0) pauseFollowing();
    return;
  }
  if (el.scrollHeight <= el.clientHeight) return;
  event.preventDefault();
  if (event.deltaY > 0 && el.scrollHeight - el.clientHeight - el.scrollTop < 1) {
    motion.stop();
    if (!props.readingPaused && !window.getSelection()?.toString()) readerPaused.value = false;
    return;
  }
  readerPaused.value = true;
  const step = event.deltaMode === 1 ? 18 : event.deltaMode === 2 ? el.clientHeight : 1;
  motion.scrollBy(el, event.deltaY * step);
}
function onSelectionChange(): void {
  const selection = window.getSelection();
  if (selection?.toString() && selection.anchorNode && scrollRef.value?.contains(selection.anchorNode)) pauseFollowing();
}
function onReadingKey(event: KeyboardEvent): void {
  if (["PageUp", "Home", "ArrowUp"].includes(event.key)) pauseFollowing();
}
watch(() => props.readingPaused, paused => { if (paused) pauseFollowing(); });

function updateScrollState(): void {
  const el = scrollRef.value;
  if (!el) return;
  const distance = el.scrollHeight - el.clientHeight - el.scrollTop;
  const movedDown = el.scrollTop > lastScrollTop;
  // A shrinking layout clamps scrollTop at the new bottom without reader input.
  if (el.scrollTop < lastScrollTop && distance > 1 && !motion.following) readerPaused.value = true;
  lastScrollTop = el.scrollTop;
  const selection = window.getSelection();
  const selecting = Boolean(selection?.toString() && selection.anchorNode && el.contains(selection.anchorNode));
  if (movedDown && distance < 4 && !selecting && !props.readingPaused) readerPaused.value = false;
  showScrollBottomButton.value = readerPaused.value && distance >= (desktop() ? 12 : BOTTOM_THRESHOLD);
  if (!showConversationNavigator.value) return;
  const readingLine = el.getBoundingClientRect().top + el.clientHeight * 0.28;
  let current = navigatorEntries.value[0]?.id ?? "";
  const entries = navigatorMessages.value;
  let low = 0, high = entries.length;
  while (low < high) {
    const middle = (low + high) >>> 1;
    const entry = entries[middle]!;
    const target = messageElements.get(entry.id);
    if (target && target.getBoundingClientRect().top <= readingLine) {
      current = entry.id;
      low = middle + 1;
    } else high = middle;
  }
  activeMessageId.value = current;
}

function previewNavigatorEntry(button: HTMLButtonElement): void {
  const rail = navigatorRef.value?.getBoundingClientRect();
  const mark = button.getBoundingClientRect();
  const center = mark.top + mark.height / 2;
  navigatorPreview.value = rail && center >= rail.top && center <= rail.bottom
    ? { text: button.getAttribute("aria-label") ?? "", offset: center - rail.top }
    : null;
}

function updateNavigatorPreview(event: Event): void {
  const list = event.currentTarget as HTMLOListElement;
  const button = list.querySelector<HTMLButtonElement>("button:hover")
    ?? list.querySelector<HTMLButtonElement>("button:focus-visible");
  if (button) previewNavigatorEntry(button);
  else navigatorPreview.value = null;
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
  activeMessageId.value = messageId;
  // Stop following the stream immediately; the scroll event may arrive later.
  pauseFollowing();
  scrollContainer.scrollTo({
    top: Math.max(0, offset - scrollContainer.clientHeight * 0.28),
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
  });
}

function previewText(message: ChatMessage): string {
  return message.content.replace(/\s+/g, " ").trim() || "用户消息";
}

watch(
  () => props.messages.length,
  async (nextCount) => {
    const forceScroll = nextCount > previousMessageCount && !readerPaused.value;
    previousMessageCount = nextCount;
    await scrollToBottomIfNeeded(forceScroll);
  },
);

// A session switch replaces the messages array.  Its message count may be
// smaller than the previously viewed session, so the length watcher above
// must not decide whether the new conversation opens at its latest message.
watch(
  () => props.sessionId,
  async () => {
    motion.stop();
    pinnedQuestion = "";
    if (bottomAnchorRef.value) bottomAnchorRef.value.style.height = "";
    readerPaused.value = false;
    previousMessageCount = props.messages.length;
    await scrollToBottomIfNeeded(true);
  },
);

// Only a live submission reserves space. Restored conversations open at the end.
watch(() => {
  if (!props.reportMode || !props.submitting) return "";
  const tail = props.messages.at(-1);
  const question = tail?.role === "user" ? tail : props.messages.at(-2);
  return question?.role === "user" ? question.id : "";
}, id => {
  if (id) {
    // Only a fresh question may start a new follow after reading a previous turn.
    if (id !== pinnedQuestion && desktop() && !props.readingPaused && !props.focusMessageId) {
      motion.stop();
      readerPaused.value = false;
      showScrollBottomButton.value = false;
    }
    pinnedQuestion = id;
    if (resize) scheduleLayout();
  }
}, { immediate: true });

watch(() => {
  const tail = props.messages.at(-1);
  return [tail?.id, tail?.status, tail?.content.length, tail?.citations?.length, tail?.table?.rows.length,
    tail?.answerView?.content_hash, tail?.deliveryDraft?.sequence, tail?.verifiedSections?.length,
    tail?.executionProgress?.sequence];
}, () => { if (!resize) void scrollToBottomIfNeeded(); });

function scheduleLayout() {
  if (layoutFrame) return;
  layoutFrame = requestAnimationFrame(() => {
    layoutFrame = 0;
    const el = scrollRef.value;
    const anchor = bottomAnchorRef.value;
    if (!el || !anchor) return;
    const question = desktop() && messageElements.get(pinnedQuestion);
    const room = question
      ? el.clientHeight - 28 - (anchor.getBoundingClientRect().top - question.getBoundingClientRect().top)
      : 0;
    const height = Math.max(1, Math.round(room)) + "px";
    if (anchor.style.height !== height) anchor.style.height = height;
    if (readerPaused.value || props.readingPaused) {
      updateScrollState();
    } else if (desktop() && !reduced() && pinnedQuestion) {
      if (motion.following || el.scrollHeight - el.clientHeight - el.scrollTop > 1) motion.follow(el);
    } else if (el.scrollHeight - el.clientHeight - el.scrollTop > 1) {
      scrollToBottom("auto");
    }
  });
}

async function scrollToBottomIfNeeded(force = false): Promise<void> {
  await nextTick();
  if (props.focusMessageId && focusedNotification === `${props.sessionId}:${props.focusMessageId}` && readerPaused.value) {
    updateScrollState();
    return;
  }
  if (resize) {
    scheduleLayout();
    return;
  }
  if (props.readingPaused || (!force && readerPaused.value)) {
    updateScrollState();
    return;
  }
  // Streaming updates must not restart a smooth-scroll animation on every character.
  scrollToBottom("auto");
  updateScrollState();
}

let focusedNotification = "";
watch(() => [props.sessionId, props.focusMessageId, props.focusMessageId && props.messages.map(m => m.persistedMessageId || m.id).join(",")], async () => {
  if (!props.focusMessageId) { focusedNotification = ""; return; }
  const target = `${props.sessionId}:${props.focusMessageId}`;
  if (focusedNotification === target) return;
  const message = props.messages.find(m => m.id === props.focusMessageId || m.persistedMessageId === props.focusMessageId);
  if (!message) return;
  await nextTick();
  if (`${props.sessionId}:${props.focusMessageId}` !== target) return;
  focusedNotification = target;
  navigateToMessage(message.id);
}, { immediate: true, flush: "post" });

function scrollToBottom(behavior: ScrollBehavior = "smooth"): void {
  motion.stop();
  readerPaused.value = false;
  const scrollContainer = scrollRef.value;
  if (scrollContainer && behavior === "smooth" && desktop() && !reduced()) {
    motion.follow(scrollContainer);
  } else if (scrollContainer) {
    if (reduced()) behavior = "auto";
    scrollContainer.scrollTo({ top: scrollContainer.scrollHeight, behavior });
  } else {
    bottomAnchorRef.value?.scrollIntoView({ behavior, block: "end" });
  }
  showScrollBottomButton.value = false;
}
</script>

<template>
  <section class="chat-container" :class="{ 'has-conversation-navigator': showConversationNavigator }">
    <div v-if="$slots.toolbar" class="conversation-toolbar">
      <slot name="toolbar" />
    </div>
    <div class="conversation-body">
    <nav v-if="showConversationNavigator" ref="navigatorRef" class="conversation-navigator" aria-label="对话目录"
      @pointerleave="navigatorPreview = null" @keydown.esc.stop="navigatorPreview = null">
      <ol class="conversation-navigator__list" @scroll.passive="updateNavigatorPreview">
        <li v-for="entry in navigatorMessages" :key="entry.id">
          <button type="button" class="conversation-navigator__entry"
            :aria-label="entry.preview" :aria-current="activeMessageId === entry.id ? 'location' : undefined"
            @pointerenter="previewNavigatorEntry($event.currentTarget as HTMLButtonElement)"
            @focus="previewNavigatorEntry($event.currentTarget as HTMLButtonElement)" @blur="navigatorPreview = null"
            @click="navigateToMessage(entry.id)">
            <span aria-hidden="true" />
          </button>
        </li>
      </ol>
      <div v-if="navigatorPreview" class="conversation-navigator__preview"
        :style="{ '--preview-offset': navigatorPreview.offset + 'px' }" aria-hidden="true">
        {{ navigatorPreview.text }}
      </div>
    </nav>
    <div ref="scrollRef" class="chat-scroll" tabindex="0" aria-label="对话内容"
      @scroll.passive="updateScrollState" @wheel="onWheel"
      @keydown="onReadingKey"
      @pointerdown="$event.target === $event.currentTarget && pauseFollowing()">
    <div ref="listRef" class="message-list">
      <div
        v-for="message in messages"
        :key="message.id"
        :ref="(element) => setMessageElement(message.id, element as Element | null)"
        class="message-anchor"
        :class="{ 'question-anchor': message.role === 'user' }"
      >
        <MessageBubble
          :message="message"
          :session-id="sessionId"
          :attachments="attachments"
          :user="auth.user"
          :audit-scope="auditScope"
          :related-concepts="relatedConcepts?.[message.id]"
          :active="message.id === activeAssistantId"
          :report-mode="reportMode"
          @text-revealed="!resize && scrollToBottomIfNeeded()"
          @reading-interaction="pauseFollowing()"
          :submitting="submitting"
          @open-citation-source="emit('openCitationSource', $event)"
          @preview-citation-source="emit('previewCitationSource', $event)"
          @open-processing="emit('openProcessing', $event)"
          @business-prompt="emit('businessPrompt', $event)"
          @reanalyze-attachment="emit('reanalyzeAttachment', $event)"
        />
      </div>
    </div>
    <div ref="bottomAnchorRef" class="scroll-anchor" aria-hidden="true" />
    </div>
    <button
      v-if="showScrollBottomButton"
      type="button"
      class="scroll-bottom-btn"
      @click="scrollToBottom('smooth')"
    >
      回到最新输出
    </button>
    </div>
  </section>
</template>

<style scoped>
.chat-scroll {
  position: relative;
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  scrollbar-gutter: stable;
  overflow-anchor: none;
  background: transparent;
}

.message-list {
  display: grid;
  gap: 26px;
  --reading-inset: var(--conversation-reading-inset, var(--workspace-pad-x));
  width: min(calc(100cqw - var(--reading-inset) - var(--workspace-pad-x)), var(--chat-content-width));
  margin: 0;
  margin-inline-start: max(var(--reading-inset), calc((100cqw - var(--chat-content-width)) / 2));
  padding: 24px 0 32px;
}

.message-anchor {
  min-width: 0;
}

.chat-container { position: relative; display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; container-type: inline-size; }
.conversation-toolbar { display: flex; flex: none; align-items: center; justify-content: flex-end; gap: 8px; min-height: 52px; padding: 8px max(var(--workspace-pad-x), calc((100% - var(--chat-content-width)) / 2)); border-bottom: var(--border-width) solid var(--c-border); }
.has-conversation-navigator {
  --conversation-rail-width: 28px;
  --conversation-reading-inset: max(var(--workspace-pad-x), calc(var(--conversation-rail-width) + 4px));
}
.conversation-body { position: relative; display: flex; flex: 1; min-width: 0; min-height: 0; }
.conversation-navigator {
  position: absolute;
  z-index: 5;
  inset-block: var(--sp-3);
  inset-inline-start: 0;
  display: flex;
  align-items: center;
  width: var(--conversation-rail-width);
  pointer-events: none;
}
.conversation-navigator__list {
  width: 100%;
  max-height: 100%;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: none;
  margin: 0;
  padding: var(--sp-1) 0;
  list-style: none;
  pointer-events: auto;
}
.conversation-navigator__entry {
  display: grid;
  place-items: center;
  width: 100%;
  height: var(--mark-step, var(--conversation-rail-width));
  border: 0;
  border-radius: var(--r-sm);
  padding: 0;
  background: transparent;
  cursor: pointer;
}
.conversation-navigator__entry span {
  width: var(--mark-width, 10px);
  height: 2px;
  border-radius: var(--r-pill);
  background: var(--c-border-strong);
  transition: width .15s ease, transform .15s ease, background-color .15s ease;
}
.conversation-navigator__list > li:has(+ li > button:is(:hover, :focus-visible)) > button:not([aria-current]) span { width: var(--mark-neighbor, 15px); transform: translateY(2px); }
.conversation-navigator__list > li:has(> button:is(:hover, :focus-visible)) + li > button:not([aria-current]) span { width: var(--mark-neighbor, 15px); transform: translateY(-2px); }
.conversation-navigator__entry[aria-current="location"] span { width: var(--mark-current, 17px); background: var(--c-text-sub); }
.conversation-navigator__entry:is(:hover, :focus-visible) span { width: var(--mark-hover, 22px); background: var(--c-brand); }
.conversation-navigator__entry:focus-visible { outline-offset: -2px; }
.conversation-navigator__preview {
  position: absolute;
  inset-inline-start: calc(100% + var(--sp-1));
  top: clamp(24px, var(--preview-offset), calc(100% - 24px));
  transform: translateY(-50%);
  width: max-content;
  max-width: min(18rem, calc(100cqw - var(--conversation-rail-width) - 2rem));
  overflow: hidden;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--r-md);
  background: var(--c-surface);
  box-shadow: var(--elevation-panel);
  color: var(--c-text);
  font-size: var(--text-label);
  line-height: var(--leading-control);
  overflow-wrap: anywhere;
}
@media (min-width: 900px) and (pointer: fine) {
  .conversation-navigator {
    --mark-step: 16px;
    --mark-width: 8px;
    --mark-neighbor: 10px;
    --mark-current: 12px;
    --mark-hover: 16px;
  }
}
@media (pointer: coarse) {
  .has-conversation-navigator { --conversation-rail-width: 44px; }
}
@media (prefers-reduced-motion: reduce) {
  .conversation-navigator__entry span { transition: none; }
}
button:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 2px; }
@container (max-width: 600px) {
  .conversation-toolbar { flex-wrap: wrap; }
}

.scroll-anchor {
  width: 100%;
  height: 1px;
}

.scroll-bottom-btn {
  position: absolute;
  right: 24px;
  bottom: 22px;
  z-index: 4;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 36px;
  margin: 0;
  border: 1px solid rgba(var(--c-brand-rgb), 0.2);
  border-radius: var(--r-pill);
  background: var(--c-surface-soft);
  color: var(--c-brand-link);
  box-shadow: 0 8px 22px rgba(36, 35, 31, 0.08);
  padding: 0 14px;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}

.scroll-bottom-btn:hover {
  background: var(--c-brand-soft);
}

</style>
