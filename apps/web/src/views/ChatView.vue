<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";

import { adminApi } from "@/api/admin";
import ChatContainer from "@/components/ChatContainer.vue";
import ChatEvidencePanel from "@/components/chat-home/ChatEvidencePanel.vue";
import ChatInputPanel from "@/components/chat-home/ChatInputPanel.vue";
import KnowledgeContextBar from "@/components/chat-home/KnowledgeContextBar.vue";
import SessionRail from "@/components/SessionRail.vue";
import { useAuthStore } from "@/stores/auth";
import { useChatStore } from "@/stores/chat";
import { useSessionsStore } from "@/stores/sessions";
import type { AdminKb, IngestionJob } from "@/types/admin";

const auth = useAuthStore();
const chat = useChatStore();
const sessions = useSessionsStore();
const router = useRouter();

const draft = ref("");
const knowledgeBases = ref<AdminKb[]>([]);
const knowledgePickerOpen = ref(false);
const knowledgeLoading = ref(false);
const knowledgeError = ref("");
const uploading = ref(false);
const uploadFeedback = ref<{ type: "info" | "success" | "error" | ""; text: string }>({
  type: "",
  text: "",
});

const qaSessions = computed(() => sessions.sessionsByType("qa"));
const hasMessages = computed(() => chat.messages.length > 0);
const latestAssistant = computed(() => chat.latestAssistant());
const selectedKnowledge = computed(
  () => knowledgeBases.value.find((kb) => kb.kb_id === chat.kbId.trim()) ?? null,
);
const hasBoundKnowledge = computed(() => Boolean(chat.kbId.trim()));
const selectedKnowledgeName = computed(() => selectedKnowledge.value?.name || chat.kbId.trim());
const knowledgeStatusTitle = computed(() =>
  hasBoundKnowledge.value ? selectedKnowledgeName.value : "未绑定知识库",
);
const knowledgeStatusSubtitle = computed(() => {
  if (!hasBoundKnowledge.value) return "文档问答前请先选择知识库。";
  return "已连接 / 可用于文档问答";
});
const uploadDisabled = computed(() => !hasBoundKnowledge.value || !auth.hasUsableApiKey);
const uploadDisabledReason = computed(() => {
  if (!auth.hasUsableApiKey) return "请先在侧边栏填写 X-API-Key";
  if (!hasBoundKnowledge.value) return "请先选择知识库";
  return "";
});

onMounted(() => {
  if (auth.hasUsableApiKey) void loadKnowledgeBases();
});

watch(
  () => sessions.activeQaSessionId,
  (sessionId) => {
    chat.selectSession(sessionId);
  },
  { immediate: true },
);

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
  const active = sessions.activeSessionFor("qa");
  const title = active.title;
  if (!hasMessages.value && (title === "Default" || title.startsWith("Session ") || title.startsWith("智能问答 "))) {
    sessions.renameSession(active.id, message.slice(0, 24));
  }
  await chat.sendMessage(message);
}

function createNewSession(): void {
  const session = sessions.createSession("qa");
  chat.selectSession(session.id);
  draft.value = "";
}

function selectSession(sessionId: string): void {
  if (sessions.selectSession(sessionId, chat.isStreaming)) {
    chat.selectSession(sessionId);
    draft.value = "";
  }
}

function deleteSession(sessionId: string): void {
  sessions.deleteSession(sessionId, chat.isStreaming);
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
    <SessionRail
      title="智能问答"
      description="知识库与业务查询"
      create-label="新建智能问答"
      :sessions="qaSessions"
      :active-session-id="sessions.activeQaSessionId"
      :locked="chat.inputLocked"
      @create="createNewSession"
      @select="selectSession"
      @remove="deleteSession"
    />

    <div class="qa-main">
      <KnowledgeContextBar
        :bound="hasBoundKnowledge"
        :title="knowledgeStatusTitle"
        :subtitle="knowledgeStatusSubtitle"
        :feedback="uploadFeedback.text"
        @clear="clearKnowledgeBinding"
        @switch-kb="openKnowledgePicker"
        @open-knowledge="router.push('/knowledge')"
      />

      <div class="chat-workspace">
        <main class="conversation-pane">
          <ChatContainer v-if="hasMessages" :messages="chat.messages" />
          <section v-else class="empty-conversation">
            <div class="empty-mark">DHE</div>
            <p>当前会话暂无消息。可提问产品参数、订单状态、工艺风险或型号对比。</p>
          </section>
          <ChatInputPanel
            v-model="draft"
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
        </main>

        <ChatEvidencePanel
          class="evidence-column"
          :bound="hasBoundKnowledge"
          :knowledge-name="selectedKnowledgeName"
          :file-count="selectedKnowledge?.file_count"
          :trace="chat.trace"
          :latest-assistant="latestAssistant"
          :is-streaming="chat.isStreaming"
        />
      </div>
    </div>
  </section>
</template>

<style scoped>
.chat-page {
  position: relative;
  display: grid;
  grid-template-columns: 230px minmax(0, 1fr);
  min-height: 100vh;
  background: #f7f5ef;
}

.qa-main {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.chat-workspace {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 316px;
  gap: 14px;
  padding: 14px;
}

.conversation-pane {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  border: 1px solid rgba(31, 35, 32, 0.06);
  border-radius: 18px;
  background:
    radial-gradient(circle at 50% 0%, rgba(238, 233, 220, 0.52), transparent 36%),
    rgba(255, 255, 252, 0.86);
  box-shadow: 0 20px 50px rgba(36, 35, 31, 0.05);
  overflow: hidden;
}

.empty-conversation {
  flex: 1;
  min-height: 0;
  display: grid;
  place-content: start center;
  justify-items: center;
  gap: 12px;
  color: #8a887e;
  padding: 210px 24px 24px;
}

.empty-mark {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 14px;
  background: #1f211d;
  color: #fffdf8;
  font-size: 12px;
  font-weight: 800;
}

.empty-conversation p {
  margin: 0;
  font-size: 14px;
}

.evidence-column {
  min-height: 0;
}

@media (max-width: 900px) {
  .chat-page {
    grid-template-columns: 1fr;
  }

  .chat-page :deep(.session-rail) {
    display: none;
  }

  .chat-workspace {
    grid-template-columns: 1fr;
    padding: 10px;
  }

  .evidence-column {
    display: none;
  }
}
</style>
