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
  const value = draft.value;
  draft.value = "";
  await chat.sendMessage(value);
}
</script>

<template>
  <section class="chat-shell">
    <aside class="sessions">
      <h1>enterprise-rag-v2</h1>
      <label class="kb-field">
        <span>kb_id</span>
        <input v-model="chat.kbId" type="text" autocomplete="off">
      </label>
      <button class="session session--active" type="button">default</button>
    </aside>

    <main class="conversation">
      <div class="conversation__scroll">
        <p v-if="!chat.messages.length" class="empty">请输入问题开始会话。</p>
        <MessageBubble v-for="message in chat.messages" :key="message.id" :message="message" />
      </div>
      <form class="composer" @submit.prevent="submit">
        <textarea
          v-model="draft"
          :disabled="chat.inputLocked"
          rows="3"
          placeholder="输入企业知识库或订单查询问题"
        />
        <div class="composer__actions">
          <button v-if="chat.isStreaming" type="button" @click="chat.abortStream">停止</button>
          <button v-else type="submit" :disabled="!draft.trim()">发送</button>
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
.chat-shell {
  display: grid;
  grid-template-columns: minmax(10rem, 15rem) minmax(0, 1fr) minmax(17rem, 22rem);
  min-height: calc(100vh - 3.2rem);
  border: 1px solid #d8dde6;
  background: #ffffff;
}

.sessions {
  border-right: 1px solid #d8dde6;
  background: #f5f7f9;
  padding: 1rem;
}

h1 {
  margin: 0 0 1rem;
  color: #172033;
  font-size: 0.98rem;
}

.kb-field {
  display: grid;
  gap: 0.35rem;
  margin-bottom: 0.9rem;
  color: #596579;
  font-size: 0.78rem;
}

.kb-field input {
  min-width: 0;
  border: 1px solid #c9d2df;
  border-radius: 8px;
  padding: 0.55rem 0.65rem;
  color: #172033;
  font: inherit;
}

.session {
  width: 100%;
  border: 1px solid #c9d2df;
  border-radius: 8px;
  background: #ffffff;
  color: #172033;
  padding: 0.65rem 0.75rem;
  text-align: left;
}

.session--active {
  border-color: #385f71;
  box-shadow: inset 3px 0 0 #385f71;
}

.conversation {
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
  min-width: 0;
  background: #eef2f5;
}

.conversation__scroll {
  display: flex;
  flex-direction: column;
  gap: 0.85rem;
  min-height: 0;
  overflow: auto;
  padding: 1rem;
}

.empty {
  margin: auto;
  color: #596579;
}

.composer {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 0.75rem;
  border-top: 1px solid #d8dde6;
  background: #ffffff;
  padding: 0.85rem;
}

textarea {
  width: 100%;
  min-width: 0;
  resize: vertical;
  border: 1px solid #c9d2df;
  border-radius: 8px;
  padding: 0.75rem;
  color: #172033;
  font: inherit;
  line-height: 1.45;
}

textarea:focus,
.kb-field input:focus {
  border-color: #385f71;
  outline: 2px solid rgba(56, 95, 113, 0.18);
}

.composer__actions {
  display: flex;
  align-items: flex-end;
}

button {
  min-width: 4.5rem;
  border: 1px solid #385f71;
  border-radius: 8px;
  background: #385f71;
  color: #ffffff;
  padding: 0.65rem 0.9rem;
  font: inherit;
  cursor: pointer;
}

button:disabled {
  border-color: #b8c1cc;
  background: #b8c1cc;
  cursor: not-allowed;
}

.side-panel {
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
  min-width: 0;
}

@media (max-width: 980px) {
  .chat-shell {
    grid-template-columns: 1fr;
  }

  .sessions {
    border-right: 0;
    border-bottom: 1px solid #d8dde6;
  }

  .side-panel {
    border-top: 1px solid #d8dde6;
  }

  .composer {
    grid-template-columns: 1fr;
  }
}
</style>
