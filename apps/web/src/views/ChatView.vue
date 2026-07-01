<script setup lang="ts">
import { computed, ref } from "vue";

import EvidenceDrawer from "@/components/EvidenceDrawer.vue";
import MessageBubble from "@/components/MessageBubble.vue";
import TracePanel from "@/components/TracePanel.vue";
import { useChatStore } from "@/stores/chat";

const chat = useChatStore();
const draft = ref("");
const latestAssistant = computed(() => chat.latestAssistant());
const citations = computed(() => latestAssistant.value?.citations ?? []);

async function submit(): Promise<void> {
  const value = draft.value.trim();
  if (!value) {
    return;
  }
  draft.value = "";
  await chat.sendMessage(value);
}
</script>

<template>
  <section class="chat-view">
    <main class="conversation">
      <header class="chat-toolbar">
        <div>
          <h1>Chat</h1>
          <p>Open chat path. Admin role is inferred only when an API key is supplied.</p>
        </div>
        <label class="kb-field">
          <span>kb_id</span>
          <input v-model="chat.kbId" type="text" autocomplete="off">
        </label>
      </header>

      <div class="conversation__scroll">
        <p v-if="!chat.messages.length" class="empty">Enter a document or order question.</p>
        <MessageBubble v-for="message in chat.messages" :key="message.id" :message="message" />
      </div>

      <form class="composer" @submit.prevent="submit">
        <textarea
          v-model="draft"
          :disabled="chat.inputLocked"
          rows="3"
          placeholder="Ask about a knowledge base, document, order, or shipment"
        />
        <div class="composer__actions">
          <button v-if="chat.isStreaming" type="button" class="secondary" @click="chat.abortStream">
            Stop
          </button>
          <button v-else type="submit" :disabled="!draft.trim()">Send</button>
        </div>
      </form>
    </main>

    <aside class="side-panel">
      <EvidenceDrawer :citations="citations" />
      <TracePanel :trace="chat.trace" />
    </aside>
  </section>
</template>

<style scoped>
.chat-view {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(280px, 360px);
  min-height: 100vh;
}

.conversation {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  min-width: 0;
  background: #edf2f7;
}

.chat-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-4);
  min-height: 72px;
  border-bottom: 1px solid var(--c-border);
  background: var(--c-surface);
  padding: 0 var(--sp-5);
}

.chat-toolbar h1 {
  margin: 0;
  color: var(--c-text);
  font-size: 20px;
}

.chat-toolbar p {
  margin: 3px 0 0;
  color: var(--c-text-muted);
  font-size: 13px;
}

.kb-field {
  display: grid;
  gap: 4px;
  min-width: 220px;
  color: var(--c-text-muted);
  font-size: 12px;
  font-weight: 700;
}

.kb-field input {
  min-width: 0;
  border: 1px solid var(--c-border-strong);
  border-radius: var(--r-sm);
  padding: 8px 10px;
  color: var(--c-text);
}

.conversation__scroll {
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
  min-height: 0;
  overflow: auto;
  padding: var(--sp-5);
}

.empty {
  margin: auto;
  color: var(--c-text-subtle);
}

.composer {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--sp-3);
  border-top: 1px solid var(--c-border);
  background: var(--c-surface);
  padding: var(--sp-4);
}

textarea {
  width: 100%;
  min-width: 0;
  resize: vertical;
  border: 1px solid var(--c-border-strong);
  border-radius: var(--r-md);
  padding: 11px 12px;
  color: var(--c-text);
  line-height: 1.45;
}

textarea:focus,
.kb-field input:focus {
  border-color: var(--c-brand);
  outline: 2px solid rgba(31, 74, 133, 0.15);
}

.composer__actions {
  display: flex;
  align-items: flex-end;
}

button {
  min-width: 76px;
  min-height: 42px;
  border: 1px solid var(--c-brand);
  border-radius: var(--r-md);
  background: var(--c-brand);
  color: #ffffff;
  padding: 0 16px;
  font-weight: 700;
}

button.secondary {
  border-color: var(--c-border-strong);
  background: var(--c-surface);
  color: var(--c-brand);
}

button:disabled {
  border-color: var(--c-border-strong);
  background: #b8c1cc;
}

.side-panel {
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
  min-width: 0;
  border-left: 1px solid var(--c-border);
  background: var(--c-surface);
}

@media (max-width: 1080px) {
  .chat-view {
    grid-template-columns: 1fr;
  }

  .side-panel {
    border-left: 0;
    border-top: 1px solid var(--c-border);
  }
}

@media (max-width: 720px) {
  .chat-toolbar,
  .composer {
    grid-template-columns: 1fr;
  }

  .chat-toolbar {
    display: grid;
  }

  .kb-field {
    min-width: 0;
  }
}
</style>
