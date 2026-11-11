<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

import { ChevronDown, List, X } from "@lucide/vue";

import MessageBubble from "@/components/MessageBubble.vue";
import { useAuthStore } from "@/stores/auth";
import type { ChatMessage } from "@/stores/chat";
import type { ChatAttachmentItem } from "@/types/chatAttachments";
import type { SourceCitation as CitationItem } from "@/utils/citationSources";
import type { RouteClarification } from "@/types/events";

const props = withDefaults(
  defineProps<{
    messages: ChatMessage[];
    sessionId?: string;
    attachments?: ChatAttachmentItem[];
    showConversationNavigator?: boolean;
    subjectChoice?: (NonNullable<RouteClarification["subject_choice"]> & {
      messageId: string; pendingId: string; expiresAt: string;
    }) | null;
    submitting?: boolean;
    pendingClarification?: { messageId: string; expiresAt: string } | null;
    canFocusComposer?: boolean;
    relatedConcepts?: Record<string, { label: string; prompt: string }[]>;
    reportMode?: boolean;
    readingPaused?: boolean;
    focusMessageId?: string;
  }>(),
  {
    sessionId: "",
    attachments: () => [],
    showConversationNavigator: false,
    pendingClarification: null,
    canFocusComposer: false,
  },
);

const emit = defineEmits<{
  openCitationSource: [payload: { citation: CitationItem; message: ChatMessage }];
  previewCitationSource: [payload: { citation: CitationItem | null; message: ChatMessage }];
  openProcessing: [message: ChatMessage];
  businessPrompt: [message: string];
  reanalyzeAttachment: [message: ChatMessage];
  subjectChoice: [payload: { pendingId: string; optionId: string }];
  focusComposer: [];
}>();

const scrollRef = ref<HTMLElement | null>(null);
const auth = useAuthStore();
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
const shouldStickToBottom = ref(true);
const readerPaused = ref(false);
const showScrollBottomButton = ref(false);
const navigatorOpen = ref(false);
const navigatorToggleRef = ref<HTMLButtonElement | null>(null);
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
    if (continuation && entries.length) entries[entries.length - 1].children.push(entry);
    else entries.push({ ...entry, children: [] });
  });
  return entries;
});
const navigatorMessages = computed(() => navigatorEntries.value.flatMap(entry => [entry, ...entry.children]));
const showConversationNavigator = computed(() => props.showConversationNavigator && navigatorEntries.value.length > 0);
const navigatorId = computed(() => `conversation-directory-${navigatorEntries.value[0]?.id ?? "empty"}`);
const activeNavigatorIndex = computed(() => navigatorEntries.value.findIndex(
  entry => entry.id === activeMessageId.value || entry.children.some(child => child.id === activeMessageId.value),
));

onMounted(() => {
  void scrollToBottomIfNeeded(true);
  document.addEventListener("selectionchange", onSelectionChange);
});
onBeforeUnmount(() => {
  messageElements.clear();
  document.removeEventListener("selectionchange", onSelectionChange);
});

function pauseFollowing(): void {
  readerPaused.value = true;
  shouldStickToBottom.value = false;
  const el = scrollRef.value;
  if (el) lastScrollTop = el.scrollTop;
  showScrollBottomButton.value = Boolean(el && el.scrollHeight - el.clientHeight - el.scrollTop >= BOTTOM_THRESHOLD);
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
  // Touch and scrollbar movement may not produce wheel/key events. Even a
  // small upward movement means the reader, not the stream, owns this position.
  if (el.scrollTop < lastScrollTop) readerPaused.value = true;
  lastScrollTop = el.scrollTop;
  const selection = window.getSelection();
  const selecting = Boolean(selection?.toString() && selection.anchorNode && el.contains(selection.anchorNode));
  if (movedDown && distance < 4 && !selecting && !props.readingPaused) readerPaused.value = false;
  shouldStickToBottom.value = !readerPaused.value && distance < BOTTOM_THRESHOLD;
  showScrollBottomButton.value = distance >= BOTTOM_THRESHOLD;
  const readingLine = el.getBoundingClientRect().top + el.clientHeight * 0.28;
  let current = navigatorEntries.value[0]?.id ?? "";
  for (const entry of navigatorMessages.value) {
    const target = messageElements.get(entry.id);
    if (target && target.getBoundingClientRect().top <= readingLine) current = entry.id;
  }
  activeMessageId.value = current;
}

function closeNavigator(): void {
  navigatorOpen.value = false;
  navigatorToggleRef.value?.focus();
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
  if (window.innerWidth < 1100) closeNavigator();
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
    readerPaused.value = false;
    previousMessageCount = props.messages.length;
    await scrollToBottomIfNeeded(true);
  },
);

watch(
  () =>
    props.messages
      .map((message) => {
        const citationLength = Array.isArray(message.citations) ? message.citations.length : 0;
        return `${message.id}:${message.status}:${message.content.length}:${citationLength}:${message.table?.rows.length ?? 0}:${message.answerView?.content_hash ?? ''}:${message.deliveryDraft?.sequence ?? 0}:${message.verifiedSections?.length ?? 0}:${message.executionProgress?.sequence ?? 0}`;
      })
      .join("|"),
  async () => {
    await scrollToBottomIfNeeded();
  },
);

async function scrollToBottomIfNeeded(force = false): Promise<void> {
  await nextTick();
  if (props.focusMessageId && focusedNotification === `${props.sessionId}:${props.focusMessageId}` && readerPaused.value) {
    updateScrollState();
    return;
  }
  if (!force && !shouldStickToBottom.value) {
    updateScrollState();
    return;
  }
  // Streaming updates must not restart a smooth-scroll animation on every character.
  scrollToBottom("auto");
}

let focusedNotification = "";
watch(() => [props.sessionId, props.focusMessageId, props.messages.map(m => m.persistedMessageId || m.id).join(",")], async () => {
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
  readerPaused.value = false;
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
  <section class="chat-container" @keydown.esc="navigatorOpen && closeNavigator()">
    <div v-if="showConversationNavigator || $slots.toolbar" class="conversation-toolbar">
      <slot name="toolbar" />
      <button v-if="showConversationNavigator" ref="navigatorToggleRef" type="button" class="directory-toggle"
        :aria-expanded="navigatorOpen" :aria-controls="navigatorId" @click="navigatorOpen = !navigatorOpen">
        <List :size="16" aria-hidden="true" /> 对话目录
        <span class="directory-count">{{ navigatorEntries.length }}<span class="sr-only"> 个问题</span></span>
        <ChevronDown :size="14" class="directory-chevron" aria-hidden="true" />
      </button>
    </div>
    <div class="conversation-body">
    <div ref="scrollRef" class="chat-scroll" tabindex="0" aria-label="对话内容"
      @scroll="updateScrollState" @wheel.passive="$event.deltaY < 0 && pauseFollowing()"
      @keydown="onReadingKey"
      @pointerdown="$event.target === $event.currentTarget && pauseFollowing()">
    <div class="message-list">
      <div
        v-for="message in messages"
        :key="message.id"
        :ref="(element) => setMessageElement(message.id, element as Element | null)"
        class="message-anchor"
      >
        <MessageBubble
          :message="message"
          :session-id="sessionId"
          :attachments="attachments"
          :user="auth.user"
          :related-concepts="relatedConcepts?.[message.id]"
          :active="message.id === activeAssistantId"
          :report-mode="reportMode"
          @text-revealed="scrollToBottomIfNeeded()"
          @reading-interaction="pauseFollowing()"
          :subject-choice="subjectChoice?.messageId === message.id ? subjectChoice : null"
          :submitting="submitting"
              :clarification="pendingClarification?.messageId === message.id ? pendingClarification : null"
              :can-focus-composer="canFocusComposer"
          @open-citation-source="emit('openCitationSource', $event)"
          @preview-citation-source="emit('previewCitationSource', $event)"
          @open-processing="emit('openProcessing', $event)"
          @business-prompt="emit('businessPrompt', $event)"
          @reanalyze-attachment="emit('reanalyzeAttachment', $event)"
          @subject-choice="emit('subjectChoice', $event)"
              @focus-composer="emit('focusComposer')"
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
    <aside v-if="showConversationNavigator && navigatorOpen" :id="navigatorId" class="conversation-navigator" aria-label="对话目录">
      <header class="conversation-navigator__header">
        <div><strong>本次对话</strong><span>{{ navigatorEntries.length }} 个问题</span></div>
        <button type="button" aria-label="收起对话目录" @click="closeNavigator"><X :size="16" aria-hidden="true" /></button>
      </header>
      <ol class="conversation-navigator__list">
        <li v-for="(entry, index) in navigatorEntries" :key="entry.id">
          <button type="button" class="conversation-navigator__entry" :class="{ 'is-active': activeMessageId === entry.id || entry.children.some(child => child.id === activeMessageId) }"
            :aria-current="activeMessageId === entry.id ? 'location' : undefined" :title="entry.preview"
            @click="navigateToMessage(entry.id)">
            <span class="entry-number" aria-hidden="true">{{ String(index + 1).padStart(2, '0') }}</span>
            <span class="entry-preview">{{ entry.preview }}</span>
          </button>
          <ol v-if="entry.children.length" class="conversation-navigator__children">
            <li v-for="child in entry.children" :key="child.id"><button type="button"
              :class="{ 'is-active': activeMessageId === child.id }" :title="child.preview"
              :aria-current="activeMessageId === child.id ? 'location' : undefined" @click="navigateToMessage(child.id)">
              <span class="continuation-label">补充条件</span><span class="entry-preview">{{ child.preview }}</span>
            </button></li>
          </ol>
        </li>
      </ol>
      <footer class="conversation-navigator__footer">
        <span v-if="activeNavigatorIndex >= 0">当前阅读 {{ String(activeNavigatorIndex + 1).padStart(2, '0') }} / {{ String(navigatorEntries.length).padStart(2, '0') }}</span>
        <span v-else>共 {{ navigatorEntries.length }} 个问题</span>
        <span class="directory-keyboard-hint"><kbd>Esc</kbd> 收起</span>
      </footer>
    </aside>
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
  width: min(calc(100cqw - 2 * var(--workspace-pad-x)), var(--chat-content-width));
  margin: 0;
  margin-inline-start: max(var(--workspace-pad-x), calc((100cqw - var(--chat-content-width)) / 2));
  padding: 24px 0 32px;
}

.message-anchor {
  min-width: 0;
}

.chat-container { position: relative; display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; container-type: inline-size; }
.conversation-toolbar { display: flex; flex: none; align-items: center; justify-content: flex-end; gap: 8px; min-height: 64px; padding: 12px var(--workspace-pad-x); border-bottom: var(--border-width) solid var(--c-border); }
.directory-toggle { display: inline-flex; flex: none; align-items: center; gap: 8px; height: 36px; border: var(--border-width) solid var(--c-border); border-radius: 8px; background: var(--c-surface-soft); color: var(--c-text-sub); padding: 5px 12px; font-size: var(--text-caption); cursor: pointer; }
.directory-toggle:hover, .directory-toggle[aria-expanded="true"] { color: var(--c-brand-link); background: var(--c-brand-soft); border-color: transparent; }
.directory-count { display: inline-grid; place-items: center; min-width: 20px; height: 20px; border-radius: 50%; background: color-mix(in srgb, var(--c-brand) 9%, var(--c-surface-soft)); color: var(--c-brand-deep); font-size: var(--text-caption); font-variant-numeric: tabular-nums; }
.directory-toggle[aria-expanded="true"] .directory-chevron { transform: rotate(180deg); }
.conversation-body { position: relative; display: flex; flex: 1; min-width: 0; min-height: 0; }
.conversation-navigator {
  position: absolute;
  z-index: 9;
  top: 59px;
  right: 24px;
  display: flex;
  flex-direction: column;
  width: min(304px, calc(100% - 48px));
  height: 392px;
  max-height: calc(100% - 82px);
  min-width: 0;
  overflow: hidden;
  margin: 0;
  border: 0;
  border-radius: 12px;
  background: var(--c-surface-soft);
  box-shadow: 0 12px 36px rgb(36 38 33 / 12%);
}
.conversation-navigator__header { display: flex; flex: none; align-items: center; justify-content: space-between; min-height: 68px; margin: 0 20px; border-bottom: var(--border-width) solid var(--c-border); }
.conversation-navigator__header > div { display: flex; align-items: baseline; gap: 10px; }
.conversation-navigator__header strong { color: var(--c-text); font-size: var(--text-body); font-weight: var(--weight-semibold); }
.conversation-navigator__header span { color: var(--c-text-sub); font-size: var(--text-caption); }
.conversation-navigator__header button { display: inline-grid; place-items: center; flex: none; width: 32px; height: 32px; margin-right: -6px; border: 0; border-radius: 6px; padding: 0; background: transparent; color: var(--c-text-sub); cursor: pointer; }
.conversation-navigator__header button:hover { background: var(--c-surface-hover); color: var(--c-text); }
.conversation-navigator ol { display: grid; gap: 4px; margin: 0; list-style: none; }
.conversation-navigator__list { flex: 1; align-content: start; min-height: 0; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; scrollbar-color: var(--c-border-strong) transparent; padding: 12px; }
.conversation-navigator__list > li { min-width: 0; }
.conversation-navigator__entry { display: flex; align-items: flex-start; gap: 12px; width: 100%; min-height: 56px; border: 0; border-radius: 8px; background: transparent; padding: 12px 10px; color: var(--c-text-sub); text-align: left; cursor: pointer; }
.conversation-navigator__entry:hover { background: var(--c-surface-hover); color: var(--c-text); }
.conversation-navigator__entry.is-active { background: var(--c-brand-soft); color: var(--c-brand-deep); }
.entry-number { display: grid; place-items: center; flex: none; width: 22px; height: 22px; border-radius: 6px; color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1; font-weight: var(--weight-medium); font-variant-numeric: tabular-nums; }
.conversation-navigator__entry.is-active .entry-number { background: var(--c-brand); color: var(--c-on-brand); }
.conversation-navigator__entry.is-active .entry-preview { font-weight: var(--weight-semibold); }
.entry-preview { display: -webkit-box; align-self: center; min-width: 0; overflow: hidden; font-size: var(--text-label); line-height: 21px; overflow-wrap: anywhere; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.conversation-navigator .conversation-navigator__children { margin: 4px 0 12px 15px; padding: 0; gap: 2px; }
.conversation-navigator__children button { width: 100%; min-height: 44px; border: 0; border-radius: 6px; background: transparent; color: var(--c-text-sub); padding: 6px 10px; text-align: left; cursor: pointer; }
.conversation-navigator__children button:hover, .conversation-navigator__children .is-active { background: var(--c-brand-soft); color: var(--c-brand-deep); }
.continuation-label { display: block; font-size: var(--text-caption); color: var(--c-text-muted); }
.conversation-navigator__footer { display: flex; flex: none; align-items: center; justify-content: space-between; gap: 12px; min-height: 44px; margin: 0 20px; border-top: var(--border-width) solid var(--c-border); color: var(--c-text-sub); font-size: var(--text-caption); font-variant-numeric: tabular-nums; }
.directory-keyboard-hint { display: inline-flex; align-items: center; gap: 6px; }
.directory-keyboard-hint kbd { border: var(--border-width) solid var(--c-border); border-radius: 4px; padding: 0 4px; font: inherit; line-height: 17px; }
button:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 2px; }
@container (max-width: 600px) {
  .conversation-toolbar { flex-wrap: wrap; }
  .directory-toggle { min-height: 44px; }
  .conversation-navigator { top: 65px; right: 12px; width: min(304px, calc(100% - 24px)); max-height: calc(100% - 77px); }
  .conversation-navigator__header, .conversation-navigator__footer { margin-inline: 16px; }
  .conversation-navigator__header button { width: 44px; height: 44px; }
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
