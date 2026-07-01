<script setup lang="ts">
import { computed, nextTick, ref } from "vue";

import MessageBubble from "@/components/MessageBubble.vue";
import { useChatStore } from "@/stores/chat";

const chat = useChatStore();
const draft = ref("");
const textareaRef = ref<HTMLTextAreaElement | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);

const hasMessages = computed(() => chat.messages.length > 0);
const hasBoundKnowledge = computed(() => Boolean(chat.kbId.trim()));
const knowledgeStatusTitle = computed(() => (hasBoundKnowledge.value ? chat.kbId : "未绑定知识库"));
const knowledgeStatusSubtitle = computed(() =>
  hasBoundKnowledge.value ? "当前知识库可用于文档问答 · 已连接" : "文档问答前请先填写 kb_id",
);

const exampleQuestions = [
  "GQ35碳纤维的拉伸强度是多少？",
  "RD7702504270054什么时候提货",
  "资料中是否说明东华能源在月球设有 PP 生产基地？",
  "东华能源有几个生产基地？",
];

async function submit(): Promise<void> {
  const value = draft.value.trim();
  if (!value) {
    return;
  }
  draft.value = "";
  await autoResize();
  await chat.sendMessage(value);
}

async function sendExampleQuestion(question: string): Promise<void> {
  if (chat.isStreaming) {
    return;
  }
  draft.value = question;
  await submit();
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    void submit();
  }
}

async function autoResize(): Promise<void> {
  await nextTick();
  const el = textareaRef.value;
  if (!el) {
    return;
  }
  el.style.height = "auto";
  el.style.height = `${Math.min(el.scrollHeight, hasMessages.value ? 130 : 150)}px`;
}

function clearKnowledgeBinding(): void {
  chat.kbId = "";
}

function openFilePicker(): void {
  fileInputRef.value?.click();
}
</script>

<template>
  <section class="chat-page" :class="{ 'has-messages': hasMessages }">
    <header class="chat-statusbar" :class="{ bound: hasBoundKnowledge }">
      <div class="status-left">
        <span class="status-dot" :class="{ active: hasBoundKnowledge }" aria-hidden="true" />
        <div class="status-copy">
          <strong>{{ knowledgeStatusTitle }}</strong>
          <span>{{ knowledgeStatusSubtitle }}</span>
        </div>
      </div>
      <div class="status-right">
        <button v-if="hasBoundKnowledge" class="status-link" type="button" @click="clearKnowledgeBinding">
          清除绑定
        </button>
        <label class="kb-inline">
          <span>kb_id</span>
          <input v-model="chat.kbId" type="text" autocomplete="off" placeholder="kb1">
        </label>
      </div>
    </header>

    <div v-if="!hasMessages" class="welcome-stage">
      <div class="welcome-copy">
        <h1 class="welcome-title">企业知识与业务数据，一处查询</h1>
        <p class="welcome-subtitle">基于文档依据与业务数据，为企业查询提供可追溯的智能回答</p>
      </div>

      <div class="example-grid" aria-label="示例问题">
        <button
          v-for="item in exampleQuestions"
          :key="item"
          class="example-card"
          type="button"
          :disabled="chat.isStreaming"
          @click="sendExampleQuestion(item)"
        >
          {{ item }}
        </button>
      </div>

      <footer class="composer-wrap">
        <form class="composer-card" @submit.prevent="submit">
          <textarea
            ref="textareaRef"
            v-model="draft"
            :disabled="chat.inputLocked"
            placeholder="输入资料问题、订单查询或继续追问..."
            @input="autoResize"
            @keydown="onKeydown"
          />
          <div class="tool-row">
            <div class="tool-left">
              <input ref="fileInputRef" class="file-input" type="file" accept=".xlsx,.docx,.pdf,.txt,.md">
              <button class="icon-btn" type="button" title="上传附件" @click="openFilePicker">⌘</button>
              <span class="knowledge-pill" :title="hasBoundKnowledge ? chat.kbId : '未绑定知识库'">
                <button class="kb-trigger" :class="{ active: hasBoundKnowledge }" type="button">
                  <span>知识库</span>
                  <strong>{{ hasBoundKnowledge ? chat.kbId : "未选择" }}</strong>
                </button>
              </span>
            </div>
            <div class="tool-right">
              <button class="send-btn" type="submit" :disabled="chat.inputLocked || !draft.trim()">
                <span>发送</span>
              </button>
            </div>
          </div>
        </form>
      </footer>
    </div>

    <template v-else>
      <section class="chat-scroll">
        <div class="chat-inner">
          <MessageBubble v-for="message in chat.messages" :key="message.id" :message="message" />
        </div>
      </section>

      <footer class="composer-wrap compact">
        <form class="composer-card" @submit.prevent="submit">
          <textarea
            ref="textareaRef"
            v-model="draft"
            :disabled="chat.inputLocked"
            placeholder="输入资料问题、订单查询或继续追问..."
            @input="autoResize"
            @keydown="onKeydown"
          />
          <div class="tool-row">
            <div class="tool-left">
              <button class="icon-btn" type="button" title="上传附件" @click="openFilePicker">⌘</button>
              <span class="knowledge-pill" :title="hasBoundKnowledge ? chat.kbId : '未绑定知识库'">
                <button class="kb-trigger" :class="{ active: hasBoundKnowledge }" type="button">
                  <span>知识库</span>
                  <strong>{{ hasBoundKnowledge ? chat.kbId : "未选择" }}</strong>
                </button>
              </span>
            </div>
            <div class="tool-right">
              <button v-if="chat.isStreaming" class="send-btn secondary" type="button" @click="chat.abortStream">
                停止
              </button>
              <button v-else class="send-btn" type="submit" :disabled="!draft.trim()">发送</button>
            </div>
          </div>
        </form>
      </footer>
    </template>
  </section>
</template>

<style scoped>
.chat-page {
  position: relative;
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  background: var(--c-bg);
}

.chat-statusbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 54px;
  border-bottom: 1px solid var(--c-border);
  background: rgba(255, 255, 255, 0.92);
  padding: 0 24px;
}

.status-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.status-dot {
  width: 9px;
  height: 9px;
  border-radius: 999px;
  background: var(--c-text-muted);
}

.status-dot.active {
  background: var(--c-success);
}

.status-copy {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.status-copy strong,
.status-copy span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.status-copy strong {
  color: var(--c-text);
  font-size: 13px;
}

.status-copy span {
  color: var(--c-text-muted);
  font-size: 12px;
}

.status-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.status-link {
  border: 0;
  background: transparent;
  color: var(--c-text-sub);
  font-size: 12px;
}

.kb-inline {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--c-text-muted);
  font-size: 12px;
}

.kb-inline input {
  width: 180px;
  height: 30px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-sm);
  background: var(--c-surface);
  padding: 0 8px;
}

.welcome-stage {
  flex: 1;
  display: grid;
  align-content: center;
  justify-items: center;
  gap: 26px;
  min-height: 0;
  padding: 48px 24px;
}

.welcome-copy {
  text-align: center;
}

.welcome-title {
  margin: 0;
  color: var(--c-text);
  font-size: 30px;
  font-weight: 700;
  letter-spacing: 0;
}

.welcome-subtitle {
  margin: 10px 0 0;
  color: var(--c-text-sub);
  font-size: 14px;
}

.example-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(240px, 1fr));
  gap: 12px;
  width: min(720px, 100%);
}

.example-card {
  min-height: 48px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface);
  color: var(--c-text-sub);
  padding: 0 16px;
  text-align: left;
  box-shadow: var(--sh-1);
}

.example-card:hover {
  border-color: var(--c-brand);
  color: var(--c-brand);
}

.chat-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  background: var(--c-bg);
}

.chat-inner {
  max-width: 960px;
  margin: 0 auto;
  padding: 20px 24px 28px;
}

.composer-wrap {
  width: min(820px, calc(100% - 48px));
  margin: 0 auto;
}

.composer-wrap.compact {
  flex: none;
  width: 100%;
  border-top: 1px solid var(--c-border);
  background: rgba(245, 247, 250, 0.86);
  padding: 14px 24px 18px;
}

.composer-wrap.compact .composer-card {
  max-width: 920px;
  margin: 0 auto;
}

.composer-card {
  border: 1px solid var(--c-border);
  border-radius: 18px;
  background: var(--c-surface);
  box-shadow: 0 14px 40px rgba(15, 23, 42, 0.1);
  padding: 13px 14px 10px;
}

textarea {
  display: block;
  width: 100%;
  min-height: 54px;
  max-height: 150px;
  resize: none;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--c-text);
  font-size: 14px;
  line-height: 1.55;
}

textarea::placeholder {
  color: var(--c-text-muted);
}

.tool-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 8px;
}

.tool-left,
.tool-right {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.file-input {
  display: none;
}

.icon-btn,
.kb-trigger,
.send-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 34px;
  border-radius: var(--r-md);
  font-size: 13px;
}

.icon-btn {
  width: 34px;
  border: 1px solid var(--c-border);
  background: var(--c-surface-2);
  color: var(--c-text-sub);
}

.kb-trigger {
  gap: 6px;
  border: 1px solid var(--c-border);
  background: var(--c-surface-2);
  color: var(--c-text-sub);
  padding: 0 10px;
}

.kb-trigger.active {
  border-color: rgba(31, 74, 133, 0.24);
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.kb-trigger strong {
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.send-btn {
  gap: 6px;
  min-width: 72px;
  border: 1px solid var(--c-brand);
  background: var(--c-brand);
  color: #fff;
  padding: 0 14px;
  font-weight: 700;
}

.send-btn.secondary {
  border-color: var(--c-border);
  background: var(--c-surface);
  color: var(--c-brand);
}

.send-btn:disabled {
  border-color: var(--c-border);
  background: var(--c-surface-hover);
  color: var(--c-text-muted);
}

@media (max-width: 900px) {
  .chat-statusbar {
    align-items: flex-start;
    flex-direction: column;
    padding: 12px 14px;
  }

  .example-grid {
    grid-template-columns: 1fr;
  }

  .composer-wrap {
    width: calc(100% - 28px);
  }
}
</style>
