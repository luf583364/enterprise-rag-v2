<script setup lang="ts">
import { nextTick, ref, watch } from "vue";

import MessageBubble from "@/components/MessageBubble.vue";
import type { ChatMessage } from "@/stores/chat";
import type { CitationItem } from "@/types/events";

const props = defineProps<{
  messages: ChatMessage[];
}>();

const emit = defineEmits<{
  openCitationSource: [payload: { citation: CitationItem; message: ChatMessage }];
  openProcessing: [message: ChatMessage];
  businessPrompt: [message: string];
}>();

const scrollRef = ref<HTMLElement | null>(null);
const bottomAnchorRef = ref<HTMLElement | null>(null);
const shouldStickToBottom = ref(true);
const showScrollBottomButton = ref(false);
const BOTTOM_THRESHOLD = 120;
let previousMessageCount = props.messages.length;

function updateScrollState(): void {
  const el = scrollRef.value;
  if (!el) return;
  const distanceToBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
  shouldStickToBottom.value = distanceToBottom < BOTTOM_THRESHOLD;
  showScrollBottomButton.value = !shouldStickToBottom.value;
}

function onScroll(): void {
  updateScrollState();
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
  bottomAnchorRef.value?.scrollIntoView({ behavior, block: "end" });
  shouldStickToBottom.value = true;
  showScrollBottomButton.value = false;
}
</script>

<template>
  <section ref="scrollRef" class="chat-scroll" @scroll="onScroll">
    <div class="message-list">
      <MessageBubble
        v-for="message in messages"
        :key="message.id"
        :message="message"
        @open-citation-source="emit('openCitationSource', $event)"
        @open-processing="emit('openProcessing', $event)"
        @business-prompt="emit('businessPrompt', $event)"
      />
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
  width: min(100%, 1040px);
  margin: 0 auto;
  padding: 14px clamp(18px, 1.8vw, 34px) 24px;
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
  border: 1px solid rgba(47, 123, 93, 0.2);
  border-radius: var(--r-pill);
  background: rgba(255, 254, 250, 0.94);
  color: #2f6d55;
  box-shadow: 0 8px 22px rgba(36, 35, 31, 0.08);
  padding: 0 14px;
  font-size: 13px;
  font-weight: 700;
}

.scroll-bottom-btn:hover {
  background: #edf6f1;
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
