<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { ArrowUp, DatabaseZap, Sparkles } from "@lucide/vue";

import AnalysisMessageCard from "@/components/business/AnalysisMessageCard.vue";
import AnalyticsEmptyState from "@/components/business/AnalyticsEmptyState.vue";
import AnalyticsErrorState from "@/components/business/AnalyticsErrorState.vue";
import ChatContainer from "@/components/ChatContainer.vue";
import { useAnalyticsStore } from "@/stores/analytics";
import { useAuthStore } from "@/stores/auth";
import type { ChatMessage } from "@/stores/chat";

const analytics = useAnalyticsStore();
const auth = useAuthStore();
const draft = ref("");
const messages = ref<ChatMessage[]>([]);
const exportNotice = ref("");
const canSubmit = computed(() => draft.value.trim().length > 0 && !analytics.isLoading);
let exportNoticeTimer: ReturnType<typeof setTimeout> | null = null;

async function sendMessage(question?: string): Promise<void> {
  if (question) draft.value = question;
  const content = draft.value.trim();
  if (!content || analytics.isLoading) return;

  archiveCurrentNarrative();
  messages.value.push(createMessage("user", content));
  draft.value = "";
  await analytics.analyze(content, { apiKey: auth.normalizedApiKey });
}

async function retry(): Promise<void> {
  if (analytics.lastQuestion) await sendMessage(analytics.lastQuestion);
}

function archiveCurrentNarrative(): void {
  const previous = analytics.response;
  if (previous?.narrative) messages.value.push(createMessage("assistant", previous.narrative));
}

function showExportNotice(): void {
  exportNotice.value = "导出功能即将支持";
  if (exportNoticeTimer) clearTimeout(exportNoticeTimer);
  exportNoticeTimer = setTimeout(() => {
    exportNotice.value = "";
    exportNoticeTimer = null;
  }, 2400);
}

function createMessage(role: "user" | "assistant", content: string): ChatMessage {
  return {
    id: `${role}-${crypto.randomUUID()}`,
    role,
    content,
    createdAt: new Date().toISOString(),
    status: "complete",
    citations: [],
  };
}

onBeforeUnmount(() => {
  if (exportNoticeTimer) clearTimeout(exportNoticeTimer);
});
</script>

<template>
  <main class="business-page">
    <header class="business-hero">
      <div class="business-hero__copy">
        <p class="business-hero__eyebrow"><DatabaseZap :size="15" /> BUSINESS WORKSPACE</p>
        <h1>把业务数据，变成可核验的回答</h1>
        <p>面向销售事实的描述性分析。每个数字来自受治理查询，并保留数据截止时间与来源。</p>
      </div>
      <nav aria-label="工作区导航">
        <RouterLink to="/dialogue">智能对话</RouterLink>
        <RouterLink to="/knowledge">知识库</RouterLink>
        <RouterLink class="is-current" to="/business">业务分析</RouterLink>
      </nav>
    </header>

    <section class="business-workspace">
      <div v-if="messages.length" class="business-workspace__history">
        <ChatContainer :messages="messages" />
      </div>

      <AnalyticsEmptyState
        v-if="analytics.status === 'empty'"
        data-testid="analytics-empty"
        @select="sendMessage"
      />

      <AnalysisMessageCard
        v-else-if="analytics.status === 'loading'"
        data-testid="analytics-loading"
        :loading="true"
      />

      <AnalyticsErrorState
        v-else-if="analytics.status === 'error' && analytics.failure"
        data-testid="analytics-error"
        :kind="analytics.failure.kind"
        :message="analytics.failure.message"
        @retry="retry"
      />

      <AnalysisMessageCard
        v-else
        data-testid="analytics-result"
        :response="analytics.response"
        @export="showExportNotice"
      />
    </section>

    <form class="business-composer" @submit.prevent="sendMessage()">
      <label for="business-message">
        <Sparkles :size="16" />
        提问销售数据
      </label>
      <div class="business-composer__input">
        <textarea
          id="business-message"
          v-model="draft"
          rows="2"
          :disabled="analytics.isLoading"
          placeholder="例如：本月各区域销售额占比"
          @keydown.ctrl.enter.prevent="sendMessage()"
          @keydown.meta.enter.prevent="sendMessage()"
        />
        <button type="submit" :disabled="!canSubmit" aria-label="发送业务问题">
          <ArrowUp :size="19" />
        </button>
      </div>
      <p>Ctrl / ⌘ + Enter 发送 · 当前数据源以后端分析响应为准</p>
    </form>

    <div v-if="exportNotice" class="business-toast" role="status">
      {{ exportNotice }}
    </div>
  </main>
</template>

<style scoped>
.business-page {
  --console-card-bg: var(--c-surface-soft);
  --console-border: var(--c-border);
  --console-border-strong: var(--c-border-strong);
  --console-card-radius: 14px;
  --console-card-shadow-soft: var(--panel-shadow-soft);
  --console-text-primary: var(--c-text);
  --console-text-secondary: var(--c-text-sub);
  --console-text-muted: var(--c-text-muted);
  --console-primary: var(--c-info);
  --console-primary-soft: var(--c-info-soft);
  --console-success: var(--c-success);
  --console-success-soft: var(--c-success-soft);
  --console-warning: var(--c-warning);
  --console-warning-soft: var(--c-warning-soft);
  --console-danger: var(--c-danger);
  --console-danger-soft: var(--c-danger-soft);
  --console-purple: #78628f;
  --console-purple-soft: #f0ebf5;
  position: relative;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: linear-gradient(180deg, rgba(var(--c-brand-rgb), 0.05), transparent 260px), var(--c-bg);
  padding-bottom: 18px;
}

.business-hero {
  display: flex;
  flex: none;
  align-items: flex-end;
  justify-content: space-between;
  gap: 30px;
  width: min(calc(100% - 2 * var(--workspace-pad-x)), var(--workspace-readable));
  margin: 0 auto;
  padding: clamp(30px, 5vw, 64px) 0 24px;
}

.business-hero__copy {
  max-width: 720px;
}

.business-hero__eyebrow,
.business-hero h1,
.business-hero__copy > p:last-child {
  margin: 0;
}

.business-hero__eyebrow {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.11em;
}

.business-hero h1 {
  margin-top: 9px;
  color: var(--c-text);
  font-size: clamp(30px, 4.4vw, 50px);
  letter-spacing: -0.035em;
  line-height: 1.12;
}

.business-hero__copy > p:last-child {
  max-width: 650px;
  margin-top: 12px;
  color: var(--c-text-sub);
  font-size: 15px;
}

.business-hero nav {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
}

.business-hero nav a {
  border-radius: 8px;
  color: var(--c-text-sub);
  padding: 7px 10px;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}

.business-hero nav a:hover,
.business-hero nav .is-current {
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
  text-decoration: none;
}

.business-workspace {
  display: grid;
  flex: 1;
  min-height: 0;
  align-content: start;
  overflow-y: auto;
  gap: 16px;
  width: min(calc(100% - 2 * var(--workspace-pad-x)), var(--workspace-readable));
  margin: 0 auto;
}

.business-workspace__history {
  max-height: 330px;
  border: 1px solid var(--c-border);
  border-radius: 14px;
  background: color-mix(in srgb, var(--c-surface) 58%, transparent);
  overflow: hidden;
}

.business-workspace__history :deep(.chat-scroll) {
  max-height: 330px;
}

.business-composer {
  position: relative;
  flex: none;
  z-index: 10;
  display: grid;
  gap: 7px;
  width: min(calc(100% - 2 * var(--workspace-pad-x)), var(--workspace-readable));
  margin: 18px auto 0;
  border: 1px solid rgba(var(--c-brand-rgb), 0.2);
  border-radius: 16px;
  background: color-mix(in srgb, var(--c-surface) 94%, transparent);
  box-shadow: 0 20px 56px rgba(31, 31, 26, 0.16);
  padding: 13px 14px 9px;
  backdrop-filter: blur(16px);
}

.business-composer label {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.business-composer__input {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}

.business-composer textarea {
  flex: 1;
  min-width: 0;
  min-height: 52px;
  max-height: 150px;
  resize: vertical;
  border: 0;
  background: transparent;
  color: var(--c-text);
  padding: 6px 2px;
  line-height: 1.55;
  outline: 0;
}

.business-composer button {
  display: grid;
  flex: none;
  place-items: center;
  width: 42px;
  height: 42px;
  border: 0;
  border-radius: 12px;
  background: var(--c-brand);
  color: var(--c-on-brand);
}

.business-composer button:hover:not(:disabled) {
  background: var(--c-brand-hover);
  transform: translateY(-1px);
}

.business-composer button:disabled {
  opacity: 0.42;
}

.business-composer > p {
  margin: 0;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

.business-toast {
  position: fixed;
  right: 24px;
  bottom: 138px;
  z-index: 20;
  border-radius: 10px;
  background: var(--c-text);
  color: #fff;
  box-shadow: var(--sh-3);
  padding: 10px 15px;
  font-weight: var(--weight-semibold);
}

@media (max-width: 820px) {
  .business-page {
    padding-bottom: 14px;
  }

  .business-hero {
    align-items: flex-start;
    flex-direction: column;
    gap: 18px;
  }

  .business-hero nav {
    justify-content: flex-start;
  }
}

@media (max-width: 560px) {
  .business-page {
    --workspace-pad-x: 14px;
  }

  .business-hero {
    padding-top: 24px;
  }

  .business-hero h1 {
    font-size: 31px;
  }

  .business-hero nav a {
    padding: 6px 8px;
    font-size: var(--text-caption);
  }

  .business-composer {
    margin-top: 14px;
    border-radius: 13px;
  }

  .business-toast {
    right: 14px;
    bottom: 132px;
    left: 14px;
    text-align: center;
  }
}
</style>
