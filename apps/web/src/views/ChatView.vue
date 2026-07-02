<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";

import { adminApi } from "@/api/admin";
import ChatComposer from "@/components/ChatComposer.vue";
import ChatContainer from "@/components/ChatContainer.vue";
import { useAuthStore } from "@/stores/auth";
import { useChatStore } from "@/stores/chat";
import { useSessionsStore } from "@/stores/sessions";
import type { AdminKb, IngestionJob } from "@/types/admin";

const auth = useAuthStore();
const chat = useChatStore();
const sessions = useSessionsStore();
const router = useRouter();

const knowledgeBases = ref<AdminKb[]>([]);
const knowledgePickerOpen = ref(false);
const knowledgeLoading = ref(false);
const knowledgeError = ref("");
const uploading = ref(false);
const uploadFeedback = ref<{ type: "info" | "success" | "error" | ""; text: string }>({
  type: "",
  text: "",
});

const hasMessages = computed(() => chat.messages.length > 0);
const selectedKnowledge = computed(
  () => knowledgeBases.value.find((kb) => kb.kb_id === chat.kbId.trim()) ?? null,
);
const hasBoundKnowledge = computed(() => Boolean(chat.kbId.trim()));
const selectedKnowledgeName = computed(() => selectedKnowledge.value?.name || chat.kbId.trim());
const knowledgeStatusTitle = computed(() =>
  hasBoundKnowledge.value ? selectedKnowledgeName.value : "未绑定知识库",
);
const knowledgeStatusSubtitle = computed(() => {
  if (!hasBoundKnowledge.value) return "文档问答前请先选择知识库";
  const fileCount = selectedKnowledge.value?.file_count;
  return fileCount === undefined
    ? "当前知识库可用于文档问答 · 已连接"
    : `当前知识库可用于文档问答 · ${fileCount} files`;
});
const uploadDisabled = computed(() => !hasBoundKnowledge.value || !auth.hasUsableApiKey);
const uploadDisabledReason = computed(() => {
  if (!auth.hasUsableApiKey) return "请先在侧边栏填写 X-API-Key";
  if (!hasBoundKnowledge.value) return "请先选择知识库";
  return "";
});

const exampleQuestions = [
  "GQ35碳纤维的拉伸强度是多少？",
  "RD7702504270054什么时候提货？",
  "资料中是否说明东华能源在月球设有 PP 生产基地？",
  "东华能源有几个生产基地？",
];

onMounted(() => {
  if (auth.hasUsableApiKey) void loadKnowledgeBases();
});

watch(
  () => auth.apiKey,
  () => {
    knowledgeBases.value = [];
    knowledgeError.value = "";
    if (auth.hasUsableApiKey) void loadKnowledgeBases();
  },
);

async function loadKnowledgeBases(): Promise<void> {
  knowledgeLoading.value = true;
  knowledgeError.value = "";
  try {
    knowledgeBases.value = await adminApi.listKbs(auth.apiKey);
  } catch (caught) {
    knowledgeError.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    knowledgeLoading.value = false;
  }
}

async function openKnowledgePicker(): Promise<void> {
  knowledgePickerOpen.value = true;
  if (!auth.hasUsableApiKey) {
    knowledgeError.value = "请先在侧边栏填写 X-API-Key";
    return;
  }
  await loadKnowledgeBases();
}

function bindKnowledge(kb: AdminKb): void {
  chat.kbId = kb.kb_id;
  knowledgePickerOpen.value = false;
}

function clearKnowledgeBinding(): void {
  chat.kbId = "";
  knowledgePickerOpen.value = false;
}

async function submit(message: string): Promise<void> {
  const title = sessions.activeSession.title;
  if (!hasMessages.value && (title === "Default" || title.startsWith("Session "))) {
    sessions.renameSession(sessions.activeSessionId, message.slice(0, 24));
  }
  await chat.sendMessage(message);
}

async function sendExampleQuestion(question: string): Promise<void> {
  if (chat.isStreaming) return;
  await submit(question);
}

function createNewSession(): void {
  const session = sessions.createSession();
  chat.selectSession(session.id);
}

async function handleUploadFile(payload: { file: File }): Promise<void> {
  if (uploading.value) return;
  const kbId = chat.kbId.trim();
  if (!auth.hasUsableApiKey) {
    setUploadFeedback("error", "请先在侧边栏填写 X-API-Key");
    return;
  }
  if (!kbId) {
    setUploadFeedback("error", "请先选择知识库");
    return;
  }

  uploading.value = true;
  setUploadFeedback("info", `上传中：${payload.file.name}`);
  try {
    const result = await adminApi.uploadDocument(auth.apiKey, kbId, payload.file, "");
    setUploadFeedback("success", `上传成功：${result.file_name || payload.file.name}`);
    chat.appendAssistantNotice(buildUploadNotice(result, selectedKnowledgeName.value || kbId));
    await loadKnowledgeBases();
  } catch (caught) {
    const message = caught instanceof Error ? caught.message : String(caught);
    setUploadFeedback("error", `上传失败：${message}`);
    chat.appendAssistantNotice(`文件上传失败：${payload.file.name}\n原因：${message}`, "error");
  } finally {
    uploading.value = false;
  }
}

function buildUploadNotice(result: IngestionJob, kbName: string): string {
  const status = result.status || "submitted";
  if (result.error) {
    return `文件处理失败：${result.file_name}\n知识库：${kbName}\n状态：${status}\n原因：${result.error}`;
  }
  return `文件已加入知识库 ${kbName}：${result.file_name}\n状态：${status}\n现在可以基于该文件提问。`;
}

function setUploadFeedback(type: "info" | "success" | "error", text: string): void {
  uploadFeedback.value = { type, text };
}
</script>

<template>
  <section class="chat-page" :class="{ 'has-messages': hasMessages }">
    <header class="chat-statusbar" :class="{ bound: hasBoundKnowledge }">
      <div class="status-left">
        <span class="status-dot" :class="{ active: hasBoundKnowledge }" aria-hidden="true" />
        <div class="status-copy">
          <strong>{{ knowledgeStatusTitle }}</strong>
          <span>{{ uploadFeedback.text || knowledgeStatusSubtitle }}</span>
        </div>
      </div>
      <div class="status-right">
        <button v-if="hasBoundKnowledge" class="status-link" type="button" @click="clearKnowledgeBinding">
          清除绑定
        </button>
        <button class="status-action" type="button" @click="openKnowledgePicker">
          {{ hasBoundKnowledge ? "切换知识库" : "选择知识库" }}
        </button>
        <button class="status-link" type="button" @click="router.push('/knowledge')">知识库管理</button>
      </div>
    </header>

    <div v-if="!hasMessages" class="welcome-stage">
      <div class="welcome-copy">
        <h1 class="welcome-title">企业知识与业务数据，一处查询</h1>
        <p class="welcome-subtitle">基于文档依据与业务数据，为企业查询提供可追溯的智能回答。</p>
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

      <ChatComposer
        :disabled="chat.inputLocked"
        :has-messages="false"
        :knowledge-name="selectedKnowledgeName"
        :knowledge-bases="knowledgeBases"
        :selected-knowledge-id="chat.kbId"
        :knowledge-picker-open="knowledgePickerOpen"
        :knowledge-loading="knowledgeLoading"
        :knowledge-error="knowledgeError"
        :upload-disabled="uploadDisabled"
        :upload-disabled-reason="uploadDisabledReason"
        :uploading="uploading"
        @send-message="submit"
        @upload-file="handleUploadFile"
        @open-knowledge-picker="openKnowledgePicker"
        @select-knowledge="bindKnowledge"
        @close-knowledge-picker="knowledgePickerOpen = false"
        @clear-knowledge="clearKnowledgeBinding"
        @new-chat="createNewSession"
      />
    </div>

    <template v-else>
      <ChatContainer :messages="chat.messages" />

      <ChatComposer
        :disabled="chat.inputLocked"
        :has-messages="true"
        :knowledge-name="selectedKnowledgeName"
        :knowledge-bases="knowledgeBases"
        :selected-knowledge-id="chat.kbId"
        :knowledge-picker-open="knowledgePickerOpen"
        :knowledge-loading="knowledgeLoading"
        :knowledge-error="knowledgeError"
        :upload-disabled="uploadDisabled"
        :upload-disabled-reason="uploadDisabledReason"
        :uploading="uploading"
        @send-message="submit"
        @upload-file="handleUploadFile"
        @open-knowledge-picker="openKnowledgePicker"
        @select-knowledge="bindKnowledge"
        @close-knowledge-picker="knowledgePickerOpen = false"
        @clear-knowledge="clearKnowledgeBinding"
        @new-chat="createNewSession"
      />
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
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  min-height: var(--topbar-h);
  border-bottom: 1px solid var(--c-border);
  background: var(--c-surface);
  padding: 10px 24px;
  z-index: 3;
}

.status-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.status-dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: var(--r-pill);
  background: var(--c-warning);
  box-shadow: 0 0 0 3px rgba(140, 84, 16, 0.14);
}

.status-dot.active {
  background: var(--c-success);
  box-shadow: 0 0 0 3px rgba(21, 122, 74, 0.14);
}

.status-copy {
  min-width: 0;
  display: grid;
  gap: 1px;
}

.status-copy strong,
.status-copy span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.status-copy strong {
  color: var(--c-text);
  font-size: 14px;
  font-weight: 600;
}

.status-copy span {
  color: var(--c-text-sub);
  font-size: 12px;
}

.status-right {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
}

.status-link,
.status-action {
  height: 30px;
  border-radius: var(--r-md);
  padding: 0 12px;
  font-size: 12px;
  font-weight: 600;
}

.status-link {
  border: 0;
  background: transparent;
  color: var(--c-text-muted);
}

.status-link:hover {
  background: var(--c-surface-hover);
  color: var(--c-text-sub);
}

.status-action {
  border: 1px solid var(--c-brand);
  background: var(--c-brand);
  color: #fff;
}

.status-action:hover {
  border-color: var(--c-brand-hover);
  background: var(--c-brand-hover);
}

.chat-statusbar.bound .status-action {
  background: var(--c-surface);
  color: var(--c-brand);
}

.chat-statusbar.bound .status-action:hover {
  background: var(--c-brand-soft);
}

.welcome-stage {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 24px;
  padding: 6vh 32px 8vh;
}

.welcome-copy {
  max-width: 720px;
  text-align: center;
}

.welcome-title {
  margin: 0;
  color: var(--c-text);
  font-size: 28px;
  font-weight: 700;
  line-height: 1.35;
}

.welcome-subtitle {
  margin: 10px 0 0;
  color: var(--c-text-sub);
  font-size: 14px;
  line-height: 1.6;
}

.example-grid {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px 10px;
  width: min(900px, 100%);
}

.example-card {
  flex: 0 0 auto;
  max-width: 100%;
  height: 36px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-pill);
  background: var(--c-surface);
  color: var(--c-text-sub);
  padding: 0 16px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
}

.example-card:hover:not(:disabled) {
  border-color: var(--c-brand);
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.example-card:disabled {
  opacity: 0.55;
}

.has-messages {
  background: var(--c-surface);
}

@media (max-width: 900px) {
  .chat-statusbar {
    align-items: flex-start;
    flex-direction: column;
    padding: 10px 14px;
  }

  .status-right {
    flex-wrap: wrap;
    justify-content: flex-end;
    width: 100%;
  }

  .welcome-stage {
    align-items: stretch;
    padding: 5vh 14px 8vh;
  }

  .welcome-title {
    font-size: 22px;
  }

  .example-grid {
    justify-content: flex-start;
  }
}
</style>
