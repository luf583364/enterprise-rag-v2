<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

import ChatContainer from "@/components/ChatContainer.vue";
import SessionRail from "@/components/SessionRail.vue";
import ChatEvidencePanel from "@/components/chat-home/ChatEvidencePanel.vue";
import DialogueComposer from "@/components/dialogue/DialogueComposer.vue";
import DialogueWorkspaceSettings from "@/components/dialogue/DialogueWorkspaceSettings.vue";
import { requestAnalyticsCapabilities } from "@/api/business";
import { listKnowledgeBases, type KnowledgeBaseSummary } from "@/api/knowledgeBases";
import { useResizableRail } from "@/composables/useResizableRail";
import { useDialogueStore } from "@/stores/dialogue";
import { useAuthStore } from "@/stores/auth";
import type { ChatMessage, TraceState } from "@/stores/chat";
import { useSessionsStore } from "@/stores/sessions";
import type { CitationItem } from "@/types/events";

const dialogue = useDialogueStore();
const auth = useAuthStore();
const sessions = useSessionsStore();
const route = useRoute();
const router = useRouter();
const draft = ref("");
const knowledgeBases = ref<KnowledgeBaseSummary[]>([]);
const knowledgeBasesLoading = ref(true);
const knowledgeBasesError = ref("");
const evidenceDrawerOpen = ref(false);
const selectedCitationId = ref<string | null>(null);
const selectedEvidenceMessageId = ref<string | null>(null);
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 300,
  minWidth: 220,
  maxWidth: 460,
});

const dialogueSessions = computed(() => sessions.sessionsByType("dialogue"));
const hasMessages = computed(() => dialogue.messages.length > 0);
const latestAssistant = computed<ChatMessage | null>(
  () => [...dialogue.messages].reverse().find((message) => message.role === "assistant") ?? null,
);
const evidenceAssistant = computed<ChatMessage | null>(() => {
  if (!selectedEvidenceMessageId.value) return latestAssistant.value;
  return (
    dialogue.messages.find(
      (message) => message.id === selectedEvidenceMessageId.value && message.role === "assistant",
    ) ?? latestAssistant.value
  );
});
const evidenceTrace = computed<TraceState>(() => {
  if (!selectedEvidenceMessageId.value) {
    return evidenceAssistant.value?.traceSnapshot ?? dialogue.trace;
  }
  return evidenceAssistant.value?.traceSnapshot ?? frozenMessageTrace(evidenceAssistant.value);
});
const selectedKnowledgeName = computed(() => {
  const selected = evidenceTrace.value.retrieval?.resource_selection?.selected_resources ?? [];
  if (selected.length) return selected.map((resource) => resource.name).join("、");
  if (dialogue.resourceScopeMode === "scoped") {
    const names = dialogue.resourceIds
      .map((resourceId) => knowledgeBases.value.find((kb) => kb.kb_id === resourceId)?.name)
      .filter((name): name is string => Boolean(name));
    return names.join("、") || "指定业务范围";
  }
  return dialogue.resourceScopeMode === "all_authorized" ? "全部授权资源" : "自动选择授权资源";
});
const evidenceIsStreaming = computed(
  () => dialogue.isStreaming && evidenceAssistant.value?.status === "streaming",
);
const composerHint = computed(() => {
  if (dialogue.routingPreference === "analytics") {
    return "当前使用经营数据引擎；查询过程与结果来源会显示在回答中。";
  }
  if (dialogue.routingPreference === "knowledge") {
    if (dialogue.resourceScopeMode === "scoped") {
      return `当前使用企业知识引擎，仅检索左侧选择的 ${dialogue.resourceIds.length} 个业务范围。`;
    }
    if (dialogue.resourceScopeMode === "all_authorized") {
      return "当前使用企业知识引擎，在全部授权资源内执行有预算上限的检索。";
    }
    return "当前使用企业知识引擎，系统会自动选择最相关的授权资源。";
  }
  return "系统会先判断问题应查询经营数据还是企业知识；需要知识时自动选择授权资源。";
});

watch(
  () => sessions.activeDialogueSessionId,
  (sessionId) => {
    dialogue.selectSession(sessionId);
    evidenceDrawerOpen.value = false;
    selectedCitationId.value = null;
    selectedEvidenceMessageId.value = null;
  },
  { immediate: true },
);

function createNewSession(): void {
  const session = sessions.createSession("dialogue");
  dialogue.selectSession(session.id);
  draft.value = "";
}

function selectSession(sessionId: string): void {
  if (sessions.selectSession(sessionId, dialogue.isStreaming)) {
    dialogue.selectSession(sessionId);
    draft.value = "";
  }
}

function deleteSession(sessionId: string): void {
  const result = sessions.deleteSession(sessionId, dialogue.isStreaming);
  if (!result.deleted || !result.nextSessionId) {
    return;
  }
  dialogue.deleteSessionData(result.sessionId, result.nextSessionId);
  if (result.deletedWasActive) {
    draft.value = "";
  }
}

function renameSession(sessionId: string, title: string): void {
  sessions.renameSession(sessionId, title);
}

function useExample(prompt: string): void {
  draft.value = prompt;
}

function consumeHomeQuestion(): void {
  const query = typeof route.query.q === "string" ? route.query.q.trim() : "";
  if (!query || dialogue.isStreaming) return;
  draft.value = query;
  const remainingQuery = { ...route.query };
  delete remainingQuery.q;
  void router.replace({ query: remainingQuery });
}

async function submit(message: string): Promise<void> {
  const active = sessions.activeSessionFor("dialogue");
  if (!hasMessages.value && active.title.startsWith("智能对话 ")) {
    sessions.renameSession(active.id, message.slice(0, 24));
  }
  evidenceDrawerOpen.value = false;
  selectedCitationId.value = null;
  selectedEvidenceMessageId.value = null;
  await dialogue.sendMessage(message);
}

function openCitationSource(payload: { citation: CitationItem; message: ChatMessage }): void {
  selectedCitationId.value = payload.citation.citation_id;
  selectedEvidenceMessageId.value = payload.message.id;
  evidenceDrawerOpen.value = true;
}

function openProcessing(message: ChatMessage): void {
  selectedCitationId.value = null;
  selectedEvidenceMessageId.value = message.id;
  evidenceDrawerOpen.value = true;
}

function frozenMessageTrace(message: ChatMessage | null): TraceState {
  return {
    requestId: message?.requestId ?? "",
    workspaceTraceId: "",
    sessionId: dialogue.sessionId,
    startedAt: null,
    context: null,
    route: null,
    retrieval: null,
    warnings: [],
    error: message?.status === "error" ? message.content : "",
    latencyMs: null,
  };
}

const examples = ref<string[]>([]);

onMounted(async () => {
  consumeHomeQuestion();
  try {
    knowledgeBases.value = await listKnowledgeBases();
    if (dialogue.resourceScopeMode === "scoped") {
      const availableIds = new Set(knowledgeBases.value.map((kb) => kb.kb_id));
      const availableSelection = dialogue.resourceIds.filter((resourceId) =>
        availableIds.has(resourceId),
      );
      if (availableSelection.length) {
        dialogue.setSelectedResourceIds(availableSelection);
      } else {
        dialogue.setResourceScopeMode("auto");
      }
    }
  } catch (error) {
    knowledgeBasesError.value = error instanceof Error ? error.message : "知识库列表加载失败";
  } finally {
    knowledgeBasesLoading.value = false;
  }
  try {
    const capabilities = await requestAnalyticsCapabilities({ apiKey: auth.normalizedApiKey });
    examples.value = capabilities.recommended_questions;
  } catch {
    examples.value = [];
  }
});
</script>

<template>
  <section class="dialogue-page" :style="workspaceRail.style.value">
    <SessionRail
      title="智能对话"
      description="业务查询与描述性分析"
      create-label="新建业务对话"
      :sessions="dialogueSessions"
      :active-session-id="sessions.activeDialogueSessionId"
      :locked="dialogue.inputLocked"
      @create="createNewSession"
      @select="selectSession"
      @rename="renameSession"
      @remove="deleteSession"
    >
      <template #controls>
        <DialogueWorkspaceSettings
          :routing-preference="dialogue.routingPreference"
          :knowledge-bases="knowledgeBases"
          :resource-scope-mode="dialogue.resourceScopeMode"
          :selected-resource-ids="dialogue.resourceIds"
          :knowledge-bases-loading="knowledgeBasesLoading"
          :knowledge-bases-error="knowledgeBasesError"
          :disabled="dialogue.inputLocked"
          @update:routing-preference="dialogue.setRoutingPreference"
          @update:resource-scope-mode="dialogue.setResourceScopeMode"
          @update:selected-resource-ids="dialogue.setSelectedResourceIds"
        />
      </template>
    </SessionRail>
    <div
      class="workspace-rail-resizer"
      role="separator"
      aria-orientation="vertical"
      title="拖拽调整会话侧边栏宽度"
      @pointerdown="workspaceRail.startResize"
    />

    <main class="dialogue-main">
      <template v-if="hasMessages">
        <ChatContainer
          :messages="dialogue.messages"
          @business-prompt="submit"
          @open-citation-source="openCitationSource"
          @open-processing="openProcessing"
        />
        <DialogueComposer
          v-model="draft"
          :disabled="dialogue.inputLocked"
          :busy="dialogue.isStreaming"
          placeholder="输入订单号、销售指标或其他业务问题..."
          :hint="composerHint"
          @send-message="submit"
        />
      </template>
      <section v-else class="agentos-empty">
        <div class="empty-card">
          <p class="eyebrow">Business Workspace · Validation</p>
          <h1>从一个业务问题开始</h1>
          <p class="subtitle">
            支持订单精确查询、销售描述性分析与普通对话。结果会按问题动态呈现，不预设固定经营看板。
          </p>
          <div class="source-state" aria-label="当前数据源状态">
            <div>
              <span>source_profile</span>
              <strong>由后端响应决定</strong>
            </div>
            <div>
              <span>freshness</span>
              <strong>提交问题后显示</strong>
            </div>
            <p>当前来源与限制以每次分析响应中的数据源说明为准。</p>
          </div>
          <div class="example-grid">
            <button v-for="item in examples" :key="item" type="button" @click="useExample(item)">
              {{ item }}
            </button>
          </div>
        </div>
        <DialogueComposer
          v-model="draft"
          class="empty-dialogue-composer"
          :disabled="dialogue.inputLocked"
          :busy="dialogue.isStreaming"
          placeholder="输入订单号、销售指标或其他业务问题..."
          :hint="composerHint"
          @send-message="submit"
        />
      </section>
    </main>

    <div
      class="evidence-backdrop"
      :class="{ open: evidenceDrawerOpen }"
      @click="evidenceDrawerOpen = false"
    />
    <aside class="evidence-column" :class="{ 'drawer-open': evidenceDrawerOpen }">
      <button
        class="drawer-close"
        type="button"
        title="关闭引用来源"
        @click="evidenceDrawerOpen = false"
      >
        ×
      </button>
      <ChatEvidencePanel
        compact
        :bound="dialogue.routingPreference !== 'analytics'"
        :knowledge-name="selectedKnowledgeName"
        :trace="evidenceTrace"
        :latest-assistant="evidenceAssistant"
        :is-streaming="evidenceIsStreaming"
        :selected-citation-id="selectedCitationId"
      />
    </aside>
  </section>
</template>

<style scoped>
.dialogue-page {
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

.dialogue-main {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.agentos-empty {
  flex: 1;
  display: grid;
  align-content: center;
  justify-items: stretch;
  gap: clamp(18px, 3vh, 30px);
  overflow: auto;
  padding: clamp(20px, 2.2vw, 38px) var(--workspace-pad-x) 40px;
}

.empty-card {
  width: min(100%, var(--chat-start-width, 1180px));
  display: grid;
  justify-items: start;
  gap: 18px;
  margin: 0 auto;
  text-align: left;
}

.eyebrow {
  margin: 0;
  color: #2f6d55;
  font-size: 13px;
  font-weight: 800;
}

h1 {
  margin: 0;
  color: #242621;
  font-size: 38px;
  font-weight: 800;
  line-height: 1.2;
}

.subtitle {
  max-width: 760px;
  margin: 0;
  color: #6f6f66;
  font-size: 15px;
  line-height: 1.7;
}

.example-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  width: 100%;
  margin-top: 8px;
}

.source-state {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 180px));
  gap: 10px;
  width: 100%;
  border: 1px solid var(--c-border);
  border-radius: 14px;
  background: rgba(255, 254, 250, 0.78);
  padding: 14px;
}

.source-state > div {
  display: grid;
  gap: 2px;
}

.source-state span {
  color: var(--c-text-muted);
  font: 10px/1.4 var(--font-mono);
}

.source-state strong {
  color: var(--c-text);
  font-size: 12px;
}

.source-state p {
  grid-column: 1 / -1;
  margin: 3px 0 0;
  border-top: 1px solid var(--c-border);
  color: var(--c-warning);
  padding-top: 9px;
  font-size: 12px;
}

.example-grid button {
  min-height: 58px;
  border: 1px solid rgba(31, 35, 32, 0.1);
  border-radius: 14px;
  background: #fffefa;
  color: #30322d;
  padding: 0 16px;
  font-size: 14px;
  font-weight: 700;
  text-align: left;
}

.example-grid button:hover {
  border-color: rgba(47, 123, 93, 0.22);
  background: #edf6f1;
}

.empty-dialogue-composer {
  width: min(100%, var(--chat-start-width, 1180px));
  margin: 0 auto;
  padding: 0;
}

@media (max-width: 1439px) {
  .example-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.evidence-column {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  z-index: 40;
  width: min(430px, 92vw);
  min-height: 0;
  overflow-y: auto;
  background: #f7f5ef;
  box-shadow: -16px 0 42px rgba(36, 35, 31, 0.16);
  padding: 16px;
  transform: translateX(100%);
  transition: transform 0.22s ease;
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

.evidence-backdrop {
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

.empty-dialogue-composer :deep(.composer-card) {
  width: 100%;
}

@media (max-width: 900px) {
  .dialogue-page {
    grid-template-columns: 1fr;
  }

  .workspace-rail-resizer {
    display: none;
  }

  .dialogue-page :deep(.session-rail) {
    display: none;
  }

  .example-grid {
    grid-template-columns: 1fr;
  }

  .source-state {
    grid-template-columns: 1fr;
  }

  .source-state p {
    grid-column: auto;
  }
}
</style>
