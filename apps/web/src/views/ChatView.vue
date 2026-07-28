<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { BookOpen, ChevronRight, Database, List, Search } from "@lucide/vue";

import { adminApi } from "@/api/admin";
import ChatContainer from "@/components/ChatContainer.vue";
import ChatEvidencePanel from "@/components/chat-home/ChatEvidencePanel.vue";
import ChatInputPanel from "@/components/chat-home/ChatInputPanel.vue";
import KnowledgeContextBar from "@/components/chat-home/KnowledgeContextBar.vue";
import SessionRail from "@/components/SessionRail.vue";
import { useResizableRail } from "@/composables/useResizableRail";
import { useAuthStore } from "@/stores/auth";
import { useChatStore } from "@/stores/chat";
import { useSessionsStore } from "@/stores/sessions";
import type { ChatMessage, TraceState } from "@/stores/chat";
import type { AdminKb, IngestionJob } from "@/types/admin";
import type { CitationItem } from "@/types/events";

const auth = useAuthStore();
const chat = useChatStore();
const sessions = useSessionsStore();
const router = useRouter();

// <1440px: evidence panel becomes a right-side drawer instead of a fixed
// column. <1100px: session rail becomes a left-side drawer too. Both closed
// by default; opened via the toolbar triggers below.
const evidenceDrawerOpen = ref(false);
const sessionDrawerOpen = ref(false);
const selectedCitationId = ref<string | null>(null);
const selectedEvidenceMessageId = ref<string | null>(null);

function frozenMessageTrace(message: ChatMessage | null): TraceState {
  return {
    requestId: message?.requestId ?? "",
    workspaceTraceId: "",
    sessionId: chat.sessionId,
    startedAt: null,
    context: null,
    route: null,
    retrieval: null,
    warnings: [],
    error: message?.status === "error" ? message.content : "",
    latencyMs: null,
  };
}
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 300,
  minWidth: 220,
  maxWidth: 460,
});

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
const exampleQuestions = [
  {
    title: "查询某牌号的产品参数与应用说明",
    description: "适合快速定位牌号、规格、应用范围与注意事项。",
  },
  {
    title: "查询订单号对应的提货或物流状态",
    description: "面向业务订单、承运与提货进度追踪。",
  },
  {
    title: "对比两个产品型号的关键性能差异",
    description: "用于参数、用途、风险和推荐场景比较。",
  },
  {
    title: "根据知识库定位某项工艺或风险说明",
    description: "从制度、工艺文件和风险说明中追溯依据。",
  },
];

const qaSessions = computed(() => sessions.sessionsByType("qa"));
const hasMessages = computed(() => chat.messages.length > 0);
const latestAssistant = computed(() => chat.latestAssistant());
const evidenceAssistant = computed(() => {
  if (!selectedEvidenceMessageId.value) {
    return latestAssistant.value;
  }
  return (
    chat.messages.find(
      (message) => message.id === selectedEvidenceMessageId.value && message.role === "assistant",
    ) ?? latestAssistant.value
  );
});
const evidenceTrace = computed<TraceState>(() => {
  if (!selectedEvidenceMessageId.value) {
    return evidenceAssistant.value?.traceSnapshot ?? chat.trace;
  }
  return evidenceAssistant.value?.traceSnapshot ?? frozenMessageTrace(evidenceAssistant.value);
});
const evidenceIsStreaming = computed(
  () => chat.isStreaming && evidenceAssistant.value?.status === "streaming",
);
const citationCount = computed(() => {
  const citations = latestAssistant.value?.citations ?? [];
  return new Set(citations.map(citationSourceKey)).size;
});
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
  if (!auth.hasUsableApiKey) return "当前账号没有知识库上传权限";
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
    evidenceDrawerOpen.value = false;
    selectedCitationId.value = null;
    selectedEvidenceMessageId.value = null;
  },
  { immediate: true },
);

watch(
  () => latestAssistant.value?.id,
  () => {
    selectedCitationId.value = null;
    selectedEvidenceMessageId.value = null;
  },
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
    knowledgeError.value = "当前账号没有知识库管理权限";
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
  evidenceDrawerOpen.value = false;
  selectedCitationId.value = null;
  selectedEvidenceMessageId.value = null;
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

function selectSessionFromDrawer(sessionId: string): void {
  selectSession(sessionId);
  sessionDrawerOpen.value = false;
}

function deleteSession(sessionId: string): void {
  const result = sessions.deleteSession(sessionId, chat.isStreaming);
  if (!result.deleted || !result.nextSessionId) {
    return;
  }
  chat.deleteSessionData(result.sessionId, result.nextSessionId);
  if (result.deletedWasActive) {
    draft.value = "";
  }
}

function renameSession(sessionId: string, title: string): void {
  sessions.renameSession(sessionId, title);
}

async function handleUploadFile(payload: { file: File }): Promise<void> {
  if (uploading.value) return;
  const kbId = chat.kbId.trim();
  if (!auth.hasUsableApiKey) {
    setUploadFeedback("error", "当前账号没有知识库上传权限");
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

function useExampleQuestion(question: string): void {
  draft.value = question;
}

function openEmptyKnowledgeAction(): void {
  if (hasBoundKnowledge.value) {
    evidenceDrawerOpen.value = true;
    return;
  }
  void openKnowledgePicker();
}

function openEvidencePanel(): void {
  selectedCitationId.value = null;
  selectedEvidenceMessageId.value = null;
  evidenceDrawerOpen.value = true;
}

function openCitationSource(payload: { citation: CitationItem; message: ChatMessage }): void {
  selectedEvidenceMessageId.value = payload.message.id;
  selectedCitationId.value = payload.citation.citation_id;
  evidenceDrawerOpen.value = true;
}

function citationSourceKey(item: CitationItem): string {
  return item.file_name || item.table_id || item.file_id || item.source_type || item.citation_id;
}
</script>

<template>
  <section class="chat-page" :class="{ 'has-messages': hasMessages }" :style="workspaceRail.style.value">
    <div class="session-backdrop" :class="{ open: sessionDrawerOpen }" @click="sessionDrawerOpen = false" />
    <div class="session-dock" :class="{ 'drawer-open': sessionDrawerOpen }">
      <SessionRail
        title="智能问答"
        description="知识库与业务查询"
        create-label="新建智能问答"
        :sessions="qaSessions"
        :active-session-id="sessions.activeQaSessionId"
        :locked="chat.inputLocked"
        @create="createNewSession"
        @select="selectSessionFromDrawer"
        @rename="renameSession"
        @remove="deleteSession"
      />
    </div>
    <div
      class="workspace-rail-resizer"
      role="separator"
      aria-orientation="vertical"
      title="拖拽调整会话侧边栏宽度"
      @pointerdown="workspaceRail.startResize"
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

      <Transition name="chat-focus">
        <div v-if="hasMessages" key="chat" class="chat-workspace">
          <div class="workspace-toolbar">
            <button class="toolbar-btn session-trigger" type="button" @click="sessionDrawerOpen = true">
              <List :size="14" />
              <span>会话列表</span>
            </button>
            <button class="toolbar-btn evidence-trigger" type="button" @click="openEvidencePanel">
              <Search :size="14" />
              <span>检索证据 / 引用来源</span>
              <span v-if="citationCount" class="toolbar-badge">{{ citationCount }}</span>
            </button>
          </div>

          <main class="conversation-pane">
            <ChatContainer v-if="hasMessages" :messages="chat.messages" @open-citation-source="openCitationSource" />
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

          <div class="evidence-backdrop" :class="{ open: evidenceDrawerOpen }" @click="evidenceDrawerOpen = false" />
          <aside class="evidence-column" :class="{ 'drawer-open': evidenceDrawerOpen }">
            <button class="drawer-close" type="button" title="关闭" @click="evidenceDrawerOpen = false">×</button>
            <ChatEvidencePanel
              :bound="hasBoundKnowledge"
              :knowledge-name="selectedKnowledgeName"
              :file-count="selectedKnowledge?.file_count"
              :trace="evidenceTrace"
              :latest-assistant="evidenceAssistant"
              :is-streaming="evidenceIsStreaming"
              :selected-citation-id="selectedCitationId"
            />
          </aside>
        </div>
      </Transition>

      <Transition name="empty-focus">
        <div v-if="!hasMessages" key="empty" class="empty-workspace">
          <div class="empty-toolbar">
            <button class="toolbar-btn session-trigger" type="button" @click="sessionDrawerOpen = true">
              <List :size="14" />
              <span>会话列表</span>
            </button>
            <button class="knowledge-summary-btn" type="button" @click="evidenceDrawerOpen = true">
              <span class="summary-dot" :class="{ active: hasBoundKnowledge }" />
              <span>知识库：{{ hasBoundKnowledge ? selectedKnowledgeName : "未绑定" }}</span>
              <strong>{{ hasBoundKnowledge ? "已连接" : "选择知识库" }}</strong>
              <ChevronRight :size="14" />
            </button>
          </div>

          <main class="empty-guide" aria-label="智能问答业务引导">
            <h1>企业知识与业务数据，一处查询</h1>
            <p class="empty-lead">可查询产品参数、订单状态、工艺风险、型号对比及知识库内容。</p>

            <button class="empty-kb-card" type="button" @click="openEmptyKnowledgeAction">
              <span class="kb-icon"><BookOpen :size="20" /></span>
              <span class="kb-card-copy">
                <strong>{{ hasBoundKnowledge ? selectedKnowledgeName : "未绑定知识库" }}</strong>
                <small>{{ hasBoundKnowledge ? "已连接 · 用于文档问答" : "选择或创建知识库后，即可开始基于企业文档与业务数据的智能问答。" }}</small>
              </span>
              <span class="kb-card-action">{{ hasBoundKnowledge ? "查看知识库上下文" : "选择知识库" }}</span>
            </button>

            <section class="example-grid" aria-label="业务示例问题">
              <div class="example-heading">
                <strong>你可以问</strong>
                <span>{{ hasBoundKnowledge ? "当前知识库可直接提问" : "以下为绑定知识库后的能力预览" }}</span>
              </div>
              <button
                v-for="item in exampleQuestions"
                :key="item.title"
                class="example-card"
                type="button"
                :disabled="!hasBoundKnowledge"
                @click="useExampleQuestion(item.title)"
              >
                <span class="example-icon"><Database :size="17" /></span>
                <strong>{{ item.title }}</strong>
                <small>{{ item.description }}</small>
                <em v-if="!hasBoundKnowledge">绑定知识库后可用</em>
              </button>
            </section>

            <ChatInputPanel
              v-model="draft"
              class="empty-composer"
              :disabled="chat.inputLocked || !hasBoundKnowledge"
              :has-messages="false"
              :placeholder="hasBoundKnowledge ? '输入问题，Enter 发送，Shift + Enter 换行...' : '选择知识库后即可输入问题...'"
              :knowledge-name="hasBoundKnowledge ? selectedKnowledgeName : '未选择知识库'"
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

          <div class="evidence-backdrop empty-evidence-backdrop" :class="{ open: evidenceDrawerOpen }" @click="evidenceDrawerOpen = false" />
          <aside class="evidence-column empty-evidence-drawer" :class="{ 'drawer-open': evidenceDrawerOpen }">
            <button class="drawer-close" type="button" title="关闭" @click="evidenceDrawerOpen = false">×</button>
            <ChatEvidencePanel
              :bound="hasBoundKnowledge"
              :knowledge-name="selectedKnowledgeName"
              :file-count="selectedKnowledge?.file_count"
              :trace="evidenceTrace"
              :latest-assistant="evidenceAssistant"
              :is-streaming="evidenceIsStreaming"
              :selected-citation-id="selectedCitationId"
            />
          </aside>
        </div>
      </Transition>
    </div>
  </section>
</template>

<style scoped>
/* Three-tier layout:
   >=1440px  full 3-column workspace (session rail + chat + evidence column).
   1100-1439px  session rail stays a column; evidence becomes a right drawer.
   <1100px  session rail also becomes a left drawer; only chat is visible by
            default. <660px additionally trims chrome so the message area
            doesn't get pushed under ~560px. */
.chat-page {
  position: relative;
  display: grid;
  grid-template-columns: var(--workspace-sidebar-w, 300px) 8px minmax(0, 1fr);
  height: 100vh;
  min-height: 0;
  background: #f7f5ef;
  overflow: hidden;
}

.workspace-rail-resizer {
  position: relative;
  z-index: 3;
  width: 8px;
  cursor: col-resize;
}

.workspace-rail-resizer::after {
  content: "";
  position: absolute;
  top: 12px;
  bottom: 12px;
  left: 3px;
  width: 2px;
  border-radius: 999px;
  background: transparent;
}

.workspace-rail-resizer:hover::after {
  background: rgba(47, 109, 85, 0.34);
}

.session-dock {
  width: 100%;
}

.qa-main {
  position: relative;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  isolation: isolate;
}

.chat-focus-enter-active,
.chat-focus-leave-active,
.empty-focus-enter-active,
.empty-focus-leave-active {
  will-change: opacity, transform, filter;
}

.chat-focus-enter-active {
  transition:
    opacity 320ms cubic-bezier(0.22, 1, 0.36, 1),
    transform 320ms cubic-bezier(0.22, 1, 0.36, 1);
}

.chat-focus-enter-from {
  opacity: 0;
  transform: translateY(14px);
}

.chat-focus-enter-to {
  opacity: 1;
  transform: translateY(0);
}

.chat-focus-leave-active {
  transition:
    opacity 180ms ease,
    transform 180ms ease;
}

.chat-focus-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

.chat-focus-enter-active .conversation-pane {
  animation: conversation-pane-dock 360ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.chat-focus-enter-active :deep(.composer-card) {
  animation: composer-focus-dock 560ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.empty-focus-enter-active {
  transition:
    opacity 240ms ease,
    transform 240ms ease;
}

.empty-focus-enter-from {
  opacity: 0;
  transform: translateY(10px);
}

.empty-focus-leave-active {
  position: absolute;
  top: 64px;
  right: 0;
  bottom: 0;
  left: 0;
  z-index: 4;
  pointer-events: none;
  transform-origin: center 58%;
  transition:
    opacity 260ms ease,
    transform 260ms ease;
}

.empty-focus-leave-to {
  opacity: 0;
  transform: translateY(-10px);
}

.empty-focus-leave-active .empty-kb-card,
.empty-focus-leave-active .example-grid {
  animation: empty-hints-collapse 260ms ease both;
}

.empty-focus-leave-active .empty-guide h1,
.empty-focus-leave-active .empty-lead {
  animation: empty-title-lift 260ms ease both;
}

.empty-focus-leave-active :deep(.composer-card) {
  animation: empty-composer-dock 320ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

@keyframes empty-hints-collapse {
  0% {
    opacity: 1;
    transform: scale(1) translateY(0);
  }

  100% {
    opacity: 0;
    transform: scale(0.98) translateY(-8px);
  }
}

@keyframes empty-title-lift {
  0% {
    opacity: 1;
    transform: translateY(0) scale(1);
  }

  100% {
    opacity: 0;
    transform: translateY(-10px);
  }
}

@keyframes empty-composer-dock {
  0% {
    opacity: 1;
    transform: translateY(0);
    box-shadow: 0 18px 44px rgba(36, 35, 31, 0.08);
  }

  100% {
    opacity: 0;
    transform: translateY(32px);
    box-shadow: 0 12px 24px rgba(36, 35, 31, 0.03);
  }
}

@keyframes conversation-pane-dock {
  0% {
    opacity: 0;
    transform: translateY(12px);
    box-shadow: 0 12px 28px rgba(36, 35, 31, 0.03);
  }

  100% {
    opacity: 1;
    transform: translateY(0);
    box-shadow: 0 20px 50px rgba(36, 35, 31, 0.05);
  }
}

@keyframes composer-focus-dock {
  0% {
    opacity: 0;
    transform: translateY(34px);
    border-color: rgba(47, 123, 93, 0.08);
    box-shadow: 0 12px 24px rgba(36, 35, 31, 0.03);
  }

  54% {
    opacity: 1;
    transform: translateY(0);
    border-color: rgba(47, 123, 93, 0.34);
    box-shadow:
      0 0 0 2px rgba(47, 123, 93, 0.1),
      0 18px 42px rgba(36, 35, 31, 0.08);
  }

  100% {
    opacity: 1;
    transform: translateY(0);
    border-color: rgba(31, 35, 32, 0.13);
    box-shadow: 0 18px 44px rgba(36, 35, 31, 0.08);
  }
}

@media (prefers-reduced-motion: reduce) {
  .chat-focus-enter-active,
  .chat-focus-leave-active,
  .empty-focus-enter-active,
  .empty-focus-leave-active {
    transition: none;
  }

  .chat-focus-enter-active .conversation-pane,
  .chat-focus-enter-active :deep(.composer-card),
  .empty-focus-leave-active .empty-kb-card,
  .empty-focus-leave-active .example-grid,
  .empty-focus-leave-active .empty-guide h1,
  .empty-focus-leave-active .empty-lead,
  .empty-focus-leave-active :deep(.composer-card) {
    animation: none;
  }
}

.chat-workspace {
  position: relative;
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: auto minmax(0, 1fr);
  gap: 8px;
  padding: 8px clamp(10px, 1.1vw, 18px) clamp(12px, 1.2vw, 20px);
}

.workspace-toolbar {
  display: flex;
  grid-column: 1 / -1;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}

.toolbar-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 9px;
  background: #fffefa;
  color: #3f423b;
  padding: 0 12px;
  font-size: 12px;
  font-weight: 700;
}

.toolbar-btn:hover {
  border-color: rgba(47, 123, 93, 0.3);
  background: #edf6f1;
}

.toolbar-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 16px;
  height: 16px;
  border-radius: 999px;
  background: #2f6d55;
  color: #fff;
  padding: 0 4px;
  font-size: 10px;
  font-weight: 800;
}

.session-trigger {
  display: none;
}

.evidence-trigger {
  display: inline-flex;
}

.conversation-pane {
  min-width: 0;
  min-height: 0;
  height: 100%;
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
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  z-index: 40;
  width: min(430px, 92vw);
  min-height: 0;
  padding: 16px;
  background: #f7f5ef;
  box-shadow: -16px 0 42px rgba(36, 35, 31, 0.16);
  transform: translateX(100%);
  transition: transform 0.22s ease;
  overflow-y: auto;
}

.evidence-column.drawer-open {
  transform: translateX(0);
}

.drawer-close {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  margin-bottom: 8px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 8px;
  background: #fffefa;
  color: #3f423b;
  font-size: 16px;
  line-height: 1;
}

.session-backdrop {
  display: none;
}

.evidence-backdrop {
  display: block;
  position: fixed;
  inset: 0;
  z-index: 39;
  background: rgba(20, 20, 17, 0.28);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.evidence-backdrop.open {
  opacity: 1;
  pointer-events: auto;
}

.empty-workspace {
  position: relative;
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  overflow: auto;
  padding: clamp(20px, 2.2vw, 38px) var(--workspace-pad-x) 40px;
}

.empty-toolbar {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  width: min(var(--chat-start-width, 1180px), 100%);
  margin: 0 auto;
}

.knowledge-summary-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 34px;
  border: 1px solid rgba(31, 35, 32, 0.11);
  border-radius: 10px;
  background: #fffefa;
  color: #454841;
  padding: 0 12px;
  font-size: 13px;
  font-weight: 650;
}

.knowledge-summary-btn:hover {
  border-color: rgba(47, 123, 93, 0.28);
  background: #edf6f1;
}

.knowledge-summary-btn strong {
  color: #2f6d55;
  font-size: 12px;
}

.summary-dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 999px;
  background: #b69249;
  box-shadow: 0 0 0 4px rgba(182, 146, 73, 0.12);
}

.summary-dot.active {
  background: #2f9f73;
  box-shadow: 0 0 0 4px rgba(47, 159, 115, 0.12);
}

.empty-guide {
  width: min(var(--chat-start-width, 1180px), 100%);
  margin: 0 auto;
  align-self: center;
  padding-block: clamp(24px, 5vh, 64px);
}

.empty-guide h1 {
  max-width: 900px;
  margin: 0;
  color: #171916;
  font-size: 40px;
  font-weight: 760;
  line-height: 1.16;
  letter-spacing: 0;
  text-align: left;
}

.empty-lead {
  max-width: 760px;
  margin: 12px 0 0;
  color: #6f716b;
  font-size: 16px;
  line-height: 1.7;
  text-align: left;
}

.empty-kb-card {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr) auto;
  align-items: center;
  gap: 14px;
  width: 100%;
  min-height: 82px;
  margin-top: 26px;
  border: 1px solid rgba(182, 146, 73, 0.24);
  border-radius: 12px;
  background: linear-gradient(90deg, rgba(255, 253, 247, 0.98), rgba(255, 248, 235, 0.82));
  color: #242621;
  padding: 16px 18px;
  text-align: left;
  box-shadow: 0 16px 38px rgba(36, 35, 31, 0.055);
}

.empty-kb-card:hover {
  border-color: rgba(47, 123, 93, 0.25);
  background: #fffefa;
}

.kb-icon {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 12px;
  background: #e5eee7;
  color: #2f6d55;
}

.kb-card-copy {
  min-width: 0;
  display: grid;
  gap: 4px;
}

.kb-card-copy strong,
.kb-card-copy small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kb-card-copy strong {
  font-size: 17px;
  font-weight: 800;
}

.kb-card-copy small {
  color: #77776f;
  font-size: 13px;
  line-height: 1.45;
}

.kb-card-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 112px;
  height: 38px;
  border-radius: 9px;
  background: #2f6d55;
  color: #fffefa;
  font-size: 13px;
  font-weight: 800;
  box-shadow: 0 10px 22px rgba(47, 109, 85, 0.18);
}

.example-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-top: 24px;
}

.example-heading {
  grid-column: 1 / -1;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 2px;
}

.example-heading strong {
  color: #242621;
  font-size: 15px;
  font-weight: 800;
}

.example-heading span {
  color: #7a7a72;
  font-size: 13px;
}

.example-card {
  min-height: 116px;
  border: 1px solid rgba(31, 35, 32, 0.1);
  border-radius: 12px;
  background: rgba(255, 254, 250, 0.82);
  color: #242621;
  padding: 15px 15px 13px;
  text-align: left;
  transition: transform 0.14s ease, border-color 0.14s ease, background 0.14s ease;
}

.example-card:hover {
  transform: translateY(-1px);
  border-color: rgba(47, 123, 93, 0.28);
  background: #fffefa;
}

.example-card:disabled {
  cursor: default;
}

.example-card:disabled:hover {
  transform: none;
  border-color: rgba(31, 35, 32, 0.1);
  background: rgba(255, 254, 250, 0.82);
}

.example-icon {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 10px;
  background: #edf6f1;
  color: #2f6d55;
  margin-bottom: 10px;
}

.example-card strong {
  display: block;
  color: #242621;
  font-size: 15px;
  font-weight: 800;
  line-height: 1.45;
}

.example-card small {
  display: block;
  margin-top: 5px;
  color: #74766f;
  font-size: 13px;
  line-height: 1.5;
}

.example-card em {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
  margin-top: 10px;
  border-radius: 999px;
  background: #f3f2ec;
  color: #77776f;
  padding: 0 9px;
  font-size: 12px;
  font-style: normal;
  font-weight: 700;
}

.empty-composer {
  display: block;
  width: 100%;
  margin: 26px auto 0;
}

@media (min-width: 1680px) {
  .chat-workspace {
    padding: 10px 22px 22px;
  }
}

.empty-workspace .empty-evidence-backdrop {
  display: block;
  position: fixed;
  inset: 0;
  z-index: 39;
  background: rgba(20, 20, 17, 0.28);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.empty-workspace .empty-evidence-backdrop.open {
  opacity: 1;
  pointer-events: auto;
}

.empty-workspace .empty-evidence-drawer {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  z-index: 40;
  width: min(400px, 92vw);
  padding: 16px;
  background: #f7f5ef;
  box-shadow: -12px 0 34px rgba(36, 35, 31, 0.14);
  transform: translateX(100%);
  transition: transform 0.22s ease;
  overflow-y: auto;
}

.empty-workspace .empty-evidence-drawer.drawer-open {
  transform: translateX(0);
}

.empty-workspace .drawer-close {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  margin-bottom: 8px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 8px;
  background: #fffefa;
  color: #3f423b;
  font-size: 16px;
  line-height: 1;
}

/* 1100-1439px: evidence column becomes a right-side drawer, session rail
   stays a normal column (per spec). Chat area gets the freed-up width. */
@media (max-width: 1439px) {
  .chat-workspace {
    grid-template-columns: minmax(0, 1fr);
  }

  .evidence-column {
    width: min(400px, 92vw);
  }
}

/* <1100px: session rail also becomes a drawer (left side). Only the chat
   area shows by default. */
@media (max-width: 1099px) {
  .chat-page {
    grid-template-columns: minmax(0, 1fr);
  }

  .workspace-rail-resizer {
    display: none;
  }

  .session-trigger {
    display: inline-flex;
  }

  .session-backdrop {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 39;
    background: rgba(20, 20, 17, 0.28);
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.2s ease;
  }

  .session-backdrop.open {
    opacity: 1;
    pointer-events: auto;
  }

  .session-dock {
    position: fixed;
    top: 0;
    left: 0;
    bottom: 0;
    z-index: 40;
    width: min(280px, 88vw);
    background: #f7f5ef;
    transform: translateX(-100%);
    transition: transform 0.22s ease;
    box-shadow: 12px 0 34px rgba(36, 35, 31, 0.14);
  }

  .session-dock.drawer-open {
    transform: translateX(0);
  }

  .chat-workspace {
    padding: 10px;
  }

  .empty-workspace {
    padding: 16px 18px 34px;
  }

  .empty-toolbar {
    justify-content: space-between;
  }

  .empty-guide {
    padding-block: 48px;
  }
}

/* <660px: chat-workspace padding + toolbar labels trimmed so the message
   area doesn't get pushed under ~560px once both drawers are already
   closed by default. */
@media (max-width: 659px) {
  .chat-workspace {
    padding: 6px;
    gap: 8px;
  }

  .toolbar-btn span {
    display: none;
  }

  .toolbar-btn {
    width: 32px;
    justify-content: center;
    padding: 0;
  }

  .empty-conversation {
    padding: 120px 16px 16px;
  }

  .empty-workspace {
    padding: 10px 10px 28px;
  }

  .knowledge-summary-btn {
    max-width: calc(100vw - 92px);
  }

  .knowledge-summary-btn span:not(.summary-dot),
  .knowledge-summary-btn strong {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .empty-guide {
    padding-block: 28px;
  }

  .empty-guide h1 {
    font-size: 30px;
  }

  .empty-lead {
    font-size: 14px;
  }

  .empty-kb-card {
    grid-template-columns: 38px minmax(0, 1fr);
  }

  .kb-card-action {
    grid-column: 2;
  }

  .example-grid {
    grid-template-columns: 1fr;
  }
}
</style>
