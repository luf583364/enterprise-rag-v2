<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

import { List, X } from "@lucide/vue";

import MessageBubble from "@/components/MessageBubble.vue";
import { useAuthStore } from "@/stores/auth";
import type { ChatMessage } from "@/stores/chat";
import type { SourceCitation as CitationItem } from "@/utils/citationSources";
import type { RouteClarification } from "@/types/events";

const props = withDefaults(
  defineProps<{
    messages: ChatMessage[];
    showConversationNavigator?: boolean;
    subjectChoice?: (NonNullable<RouteClarification["subject_choice"]> & {
      messageId: string; pendingId: string; expiresAt: string;
    }) | null;
    submitting?: boolean;
    relatedConcepts?: Record<string, { label: string; prompt: string }[]>;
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
  subjectChoice: [payload: { pendingId: string; optionId: string }];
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
const showScrollBottomButton = ref(false);
const navigatorOpen = ref(typeof window === "undefined" || window.innerWidth >= 1440);
const navigatorToggleRef = ref<HTMLButtonElement | null>(null);
const activeMessageId = ref("");
const BOTTOM_THRESHOLD = 120;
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

onMounted(() => {
  void scrollToBottomIfNeeded(true);
});
onBeforeUnmount(() => messageElements.clear());

function updateScrollState(): void {
  const el = scrollRef.value;
  if (!el) return;
  shouldStickToBottom.value = el.scrollHeight - el.clientHeight - el.scrollTop < BOTTOM_THRESHOLD;
  showScrollBottomButton.value = !shouldStickToBottom.value;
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
  shouldStickToBottom.value = false;
  showScrollBottomButton.value = true;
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
    const forceScroll = nextCount > previousMessageCount;
    previousMessageCount = nextCount;
    await scrollToBottomIfNeeded(forceScroll);
  },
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
  <section class="chat-container" @keydown.esc="navigatorOpen && closeNavigator()">
    <div v-if="showConversationNavigator" class="conversation-toolbar">
      <button ref="navigatorToggleRef" type="button" class="directory-toggle"
        :aria-expanded="navigatorOpen" :aria-controls="navigatorId" @click="navigatorOpen = !navigatorOpen">
        <List :size="16" aria-hidden="true" /> 对话目录 <span>{{ navigatorEntries.length }} 个问题</span>
      </button>
    </div>
    <div class="conversation-body">
    <div ref="scrollRef" class="chat-scroll" @scroll="updateScrollState">
    <div class="message-list">
      <div
        v-for="message in messages"
        :key="message.id"
        :ref="(element) => setMessageElement(message.id, element as Element | null)"
        class="message-anchor"
      >
        <MessageBubble
          :message="message"
          :user="auth.user"
          :related-concepts="relatedConcepts?.[message.id]"
          :active="message.id === activeAssistantId"
          :subject-choice="subjectChoice?.messageId === message.id ? subjectChoice : null"
          :submitting="submitting"
          @open-citation-source="emit('openCitationSource', $event)"
          @preview-citation-source="emit('previewCitationSource', $event)"
          @open-processing="emit('openProcessing', $event)"
          @business-prompt="emit('businessPrompt', $event)"
          @reanalyze-attachment="emit('reanalyzeAttachment', $event)"
          @subject-choice="emit('subjectChoice', $event)"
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
    </div>
    <aside v-if="showConversationNavigator && navigatorOpen" :id="navigatorId" class="conversation-navigator" aria-label="对话目录">
      <header><strong>对话目录</strong><button type="button" aria-label="收起对话目录" @click="closeNavigator"><X :size="16" aria-hidden="true" /></button></header>
      <ol>
        <li v-for="entry in navigatorEntries" :key="entry.id">
          <button type="button" class="conversation-navigator__entry" :class="{ 'is-active': activeMessageId === entry.id || entry.children.some(child => child.id === activeMessageId) }"
            :aria-current="activeMessageId === entry.id ? 'location' : undefined" :title="entry.preview"
            @click="navigateToMessage(entry.id)">
            <span class="entry-dot" aria-hidden="true" /><span class="entry-preview">{{ entry.preview }}</span>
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
  background: transparent;
}

.message-list {
  display: grid;
  gap: 26px;
  width: min(calc(100% - 2 * var(--workspace-pad-x)), var(--chat-content-width));
  margin: 0 auto;
  padding: 24px 0 32px;
}

.message-anchor {
  min-width: 0;
}

.chat-container { position: relative; display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; container-type: inline-size; }
.conversation-toolbar { display: flex; justify-content: flex-end; padding: 8px 24px 4px; }
.directory-toggle, .conversation-navigator header button { display: inline-flex; align-items: center; gap: 7px; min-height: 34px; border: 0; border-radius: 6px; background: transparent; color: var(--c-text-sub); padding: 5px 8px; cursor: pointer; }
.directory-toggle:hover, .conversation-navigator header button:hover { background: var(--c-brand-soft); }
.directory-toggle span { color: var(--c-text-muted); font-variant-numeric: tabular-nums; }
.conversation-body { display: flex; flex: 1; min-width: 0; min-height: 0; }
.conversation-navigator { flex: 0 0 184px; min-width: 0; overflow-y: auto; margin: 20px 20px 24px 0; border-left: 1px solid var(--c-border); padding: 0 0 0 16px; }
.conversation-navigator header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; color: var(--c-text-sub); font-size: 12px; }
.conversation-navigator ol { display: grid; gap: 6px; margin: 0; padding: 0; list-style: none; }
.conversation-navigator__entry { display: flex; align-items: baseline; gap: 10px; width: 100%; min-height: 44px; border: 0; border-radius: 6px; background: transparent; padding: 10px; color: var(--c-text-sub); text-align: left; cursor: pointer; }
.conversation-navigator__entry:hover, .conversation-navigator__entry.is-active { background: var(--c-brand-soft); color: var(--c-brand-deep); }
.entry-dot { flex: none; width: 5px; height: 5px; border-radius: 50%; margin-top: 7px; background: currentColor; }
.entry-preview { display: -webkit-box; overflow: hidden; font-size: 12px; line-height: 1.7; overflow-wrap: anywhere; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.conversation-navigator .conversation-navigator__children { margin: 4px 0 12px 15px; gap: 2px; }
.conversation-navigator__children button { width: 100%; min-height: 44px; border: 0; border-radius: 6px; background: transparent; color: var(--c-text-sub); padding: 6px 10px; text-align: left; cursor: pointer; }
.conversation-navigator__children button:hover, .conversation-navigator__children .is-active { background: var(--c-brand-soft); color: var(--c-brand-deep); }
.continuation-label { display: block; font-size: 11px; color: var(--c-text-muted); }
button:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 2px; }
@media (max-width: 1099px) {
  .conversation-navigator { position: absolute; z-index: 9; top: 46px; bottom: 0; right: 12px; width: min(260px, calc(100% - 24px)); margin: 0 0 12px; border: 1px solid var(--c-border); border-radius: 10px; background: var(--c-surface-soft); box-shadow: var(--shadow-md); padding: 16px; }
}
@container (max-width: 800px) {
  .conversation-navigator { position: absolute; z-index: 9; top: 46px; bottom: 0; right: 12px; width: min(260px, calc(100% - 24px)); margin: 0 0 12px; border: 1px solid var(--c-border); border-radius: 10px; background: var(--c-surface-soft); box-shadow: var(--sh-2); padding: 16px; }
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
