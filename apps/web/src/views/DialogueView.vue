<script setup lang="ts">
import { computed, ref, watch } from "vue";

import ChatContainer from "@/components/ChatContainer.vue";
import SessionRail from "@/components/SessionRail.vue";
import DialogueComposer from "@/components/dialogue/DialogueComposer.vue";
import { useResizableRail } from "@/composables/useResizableRail";
import { useDialogueStore } from "@/stores/dialogue";
import { useSessionsStore } from "@/stores/sessions";

const dialogue = useDialogueStore();
const sessions = useSessionsStore();
const draft = ref("");
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 300,
  minWidth: 220,
  maxWidth: 460,
});

const dialogueSessions = computed(() => sessions.sessionsByType("dialogue"));
const hasMessages = computed(() => dialogue.messages.length > 0);

watch(
  () => sessions.activeDialogueSessionId,
  (sessionId) => {
    dialogue.selectSession(sessionId);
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

async function submit(message: string): Promise<void> {
  const active = sessions.activeSessionFor("dialogue");
  if (!hasMessages.value && active.title.startsWith("智能对话 ")) {
    sessions.renameSession(active.id, message.slice(0, 24));
  }
  await dialogue.sendMessage(message);
}

const examples = [
  "帮我把这段内容整理成会议纪要",
  "解释一下这段代码的核心逻辑",
  "给我 5 个产品发布会标题方向",
  "把这段文字改写得更正式一些",
];
</script>

<template>
  <section class="dialogue-page" :style="workspaceRail.style.value">
    <SessionRail
      title="智能对话"
      description="普通大模型对话"
      create-label="新建智能对话"
      :sessions="dialogueSessions"
      :active-session-id="sessions.activeDialogueSessionId"
      :locked="dialogue.inputLocked"
      @create="createNewSession"
      @select="selectSession"
      @rename="renameSession"
      @remove="deleteSession"
    />
    <div
      class="workspace-rail-resizer"
      role="separator"
      aria-orientation="vertical"
      title="拖拽调整会话侧边栏宽度"
      @pointerdown="workspaceRail.startResize"
    />

    <main class="dialogue-main">
      <template v-if="hasMessages">
        <ChatContainer :messages="dialogue.messages" />
        <DialogueComposer v-model="draft" :disabled="dialogue.inputLocked" @send-message="submit" />
      </template>
      <section v-else class="agentos-empty">
        <div class="empty-card">
          <p class="eyebrow">AgentOS</p>
          <h1>智能对话</h1>
          <p class="subtitle">
            用于写作、解释、头脑风暴、整理内容与开发辅助。该页面不会自动调用知识库或数据库。
          </p>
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
          @send-message="submit"
        />
      </section>
    </main>
  </section>
</template>

<style scoped>
.dialogue-page {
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
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  width: 100%;
  margin-top: 8px;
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
}
</style>
