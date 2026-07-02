<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { RouterView, useRoute, useRouter } from "vue-router";

import AppIcon from "@/components/AppIcon.vue";
import { useAuthStore } from "@/stores/auth";
import { useChatStore } from "@/stores/chat";
import { useSessionsStore } from "@/stores/sessions";

const auth = useAuthStore();
const chat = useChatStore();
const route = useRoute();
const router = useRouter();
const sessions = useSessionsStore();

const collapsed = ref(false);
const searchText = ref("");

const currentView = computed<"chat" | "kb" | "observability">(() => {
  if (route.path.startsWith("/knowledge")) return "kb";
  if (route.path.startsWith("/console") || route.path.startsWith("/admin")) return "observability";
  return "chat";
});
const showGlobalSidebar = computed(() => currentView.value !== "observability");
const filteredSessions = computed(() => {
  const keyword = searchText.value.trim().toLowerCase();
  if (!keyword) return sessions.sessions;
  return sessions.sessions.filter((session) => session.title.toLowerCase().includes(keyword));
});
const displayUserName = computed(() => (auth.hasUsableApiKey ? "API Key 已配置" : "未配置 API Key"));
const avatarLetter = computed(() => (auth.hasUsableApiKey ? "A" : "D"));

watch(
  () => sessions.activeSessionId,
  (sessionId) => {
    chat.selectSession(sessionId);
  },
  { immediate: true },
);

async function openChat(): Promise<void> {
  await router.push("/");
}

async function openKnowledge(): Promise<void> {
  await router.push("/knowledge");
}

async function openConsole(): Promise<void> {
  await router.push("/admin/overview");
}

async function createNewSession(): Promise<void> {
  const session = sessions.createSession();
  chat.selectSession(session.id);
  await router.push("/");
}

async function switchSession(sessionId: string): Promise<void> {
  if (sessions.selectSession(sessionId, chat.isStreaming)) {
    chat.selectSession(sessionId);
    await router.push("/");
  }
}

function deleteSession(sessionId: string): void {
  sessions.deleteSession(sessionId, chat.isStreaming);
}
</script>

<template>
  <div
    class="app-shell"
    :class="{ 'sidebar-collapsed': collapsed, 'obs-mode': currentView === 'observability' }"
  >
    <aside v-if="showGlobalSidebar" class="sidebar" :class="{ collapsed }">
      <div class="brand-row">
        <button class="brand-mark" type="button" title="新对话" @click="createNewSession">DHE</button>
        <div class="brand-copy">
          <strong class="brand-name">企业智能知识助手</strong>
          <span class="brand-subtitle">知识库问答与业务数据查询</span>
        </div>
        <button
          class="collapse-btn"
          type="button"
          :title="collapsed ? '展开侧边栏' : '折叠侧边栏'"
          @click="collapsed = !collapsed"
        >
          <AppIcon :name="collapsed ? 'chevronRight' : 'chevronLeft'" :size="15" />
        </button>
      </div>

      <div class="search-box">
        <AppIcon name="search" :size="14" />
        <input v-model="searchText" type="search" placeholder="搜索对话">
      </div>

      <nav class="menu-section">
        <p class="section-label">应用</p>
        <button class="menu-item" :class="{ active: currentView === 'chat' }" type="button" @click="openChat">
          <span class="item-icon"><AppIcon name="message" /></span>
          <span class="item-text">智能问答</span>
        </button>
        <button class="menu-item" :class="{ active: currentView === 'kb' }" type="button" @click="openKnowledge">
          <span class="item-icon"><AppIcon name="folder" /></span>
          <span class="item-text">知识库管理</span>
        </button>
        <button
          class="menu-item"
          :class="{ active: currentView === 'observability' }"
          type="button"
          @click="openConsole"
        >
          <span class="item-icon"><AppIcon name="activity" /></span>
          <span class="item-text">运行观测</span>
        </button>
      </nav>

      <section class="recent-section">
        <div class="section-head">
          <p class="section-label">最近会话</p>
          <button class="mini-action" type="button" title="新建对话" @click="createNewSession">
            <AppIcon name="plus" :size="14" />
          </button>
        </div>
        <div class="session-list">
          <button
            v-for="session in filteredSessions"
            :key="session.id"
            class="session-item"
            :class="{ active: session.id === sessions.activeSessionId && currentView === 'chat' }"
            type="button"
            @click="switchSession(session.id)"
          >
            <span class="session-icon"><AppIcon name="messageCircle" :size="14" /></span>
            <span class="session-title">{{ session.title || "新对话" }}</span>
            <span class="delete-btn" title="删除会话" @click.stop="deleteSession(session.id)">
              <AppIcon name="trash" :size="13" />
            </span>
          </button>
          <div v-if="!filteredSessions.length" class="empty-tip">暂无会话</div>
        </div>
      </section>

      <footer class="sidebar-footer">
        <label v-if="!collapsed" class="api-key-row">
          <span>X-API-Key</span>
          <input
            :value="auth.apiKey"
            type="password"
            autocomplete="off"
            placeholder="管理/观测需要"
            @input="auth.setApiKey(($event.target as HTMLInputElement).value)"
          >
        </label>
        <div class="user-row" :class="{ collapsed }">
          <div class="user-avatar" :title="displayUserName">{{ avatarLetter }}</div>
          <div v-if="!collapsed" class="user-info">
            <strong>{{ displayUserName }}</strong>
            <span>{{ auth.hasUsableApiKey ? "管理账号" : "演示账号" }}</span>
          </div>
        </div>
      </footer>
    </aside>

    <main class="main-panel">
      <RouterView />
    </main>
  </div>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
  background: var(--c-bg);
}

.sidebar {
  position: fixed;
  inset: 0 auto 0 0;
  z-index: 10;
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: var(--sidebar-w);
  height: 100vh;
  border-right: 1px solid var(--c-border);
  background: var(--c-surface);
  padding: 14px 10px 12px;
  transition: width 0.18s ease;
}

.sidebar.collapsed {
  align-items: center;
  width: var(--sidebar-w-collapsed);
  padding: 14px 6px 12px;
}

.main-panel {
  min-width: 0;
  min-height: 100vh;
  margin-left: var(--sidebar-w);
  transition: margin-left 0.18s ease;
}

.sidebar-collapsed .main-panel {
  margin-left: var(--sidebar-w-collapsed);
}

.obs-mode .main-panel {
  margin-left: 0;
}

.brand-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 4px;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 40px;
  height: 32px;
  border: 1px solid var(--c-brand);
  border-radius: var(--r-md);
  background: var(--c-brand);
  color: #fff;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.8px;
}

.brand-mark:hover {
  background: var(--c-brand-hover);
}

.brand-copy {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 2px;
}

.brand-name,
.brand-subtitle {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.brand-name {
  color: var(--c-text);
  font-size: 13px;
  font-weight: 600;
}

.brand-subtitle {
  color: var(--c-text-muted);
  font-size: 11px;
}

.collapse-btn,
.mini-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--c-text-muted);
}

.collapse-btn:hover,
.mini-action:hover {
  background: var(--c-surface-hover);
  color: var(--c-text);
}

.search-box {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface-2);
  color: var(--c-text-muted);
  padding: 0 10px;
}

.search-box:focus-within {
  border-color: var(--c-brand);
  background: var(--c-surface);
  box-shadow: 0 0 0 2px rgba(31, 74, 133, 0.1);
}

.search-box input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--c-text);
  font-size: 12px;
}

.menu-section,
.recent-section {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-right: 2px;
}

.section-label {
  margin: 8px 8px 4px;
  color: var(--c-text-muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.4px;
  text-transform: uppercase;
}

.menu-item,
.session-item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  min-height: 32px;
  border: 0;
  border-radius: var(--r-md);
  background: transparent;
  color: var(--c-text-sub);
  padding: 0 10px;
  text-align: left;
  font-size: 13px;
}

.menu-item:hover,
.session-item:hover {
  background: var(--c-surface-hover);
  color: var(--c-text);
}

.menu-item.active {
  background: var(--c-brand-soft);
  color: var(--c-brand);
  font-weight: 600;
}

.session-item.active {
  background: var(--c-surface-hover);
  color: var(--c-text);
}

.item-icon,
.session-icon {
  flex: none;
  width: 18px;
  display: inline-flex;
  justify-content: center;
  color: currentColor;
}

.item-text,
.session-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.recent-section {
  flex: 1;
  min-height: 0;
  border-top: 1px solid var(--c-border);
  padding-top: 4px;
}

.session-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding-right: 2px;
}

.delete-btn {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: var(--r-sm);
  color: var(--c-text-muted);
  opacity: 0;
}

.session-item:hover .delete-btn {
  opacity: 1;
}

.delete-btn:hover {
  background: var(--c-danger-bg);
  color: var(--c-danger);
}

.empty-tip {
  padding: 8px 10px;
  color: var(--c-text-muted);
  font-size: 12px;
}

.sidebar-footer {
  display: grid;
  gap: 8px;
  border-top: 1px solid var(--c-border);
  padding-top: 10px;
}

.api-key-row {
  display: grid;
  gap: 5px;
  padding: 0 8px;
  color: var(--c-text-muted);
  font-size: 11px;
  font-weight: 600;
}

.api-key-row input {
  min-width: 0;
  height: 30px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-sm);
  background: var(--c-surface-2);
  padding: 0 8px;
  font-size: 12px;
}

.api-key-row input:focus {
  border-color: var(--c-brand);
  outline: 2px solid rgba(31, 74, 133, 0.1);
}

.user-row {
  display: flex;
  align-items: center;
  gap: 8px;
  border-radius: var(--r-md);
  padding: 6px 8px;
}

.user-row:hover {
  background: var(--c-surface-hover);
}

.user-avatar {
  display: grid;
  flex: none;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: var(--r-pill);
  background: var(--c-brand-soft);
  color: var(--c-brand);
  font-size: 12px;
  font-weight: 700;
}

.user-info {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 1px;
}

.user-info strong,
.user-info span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.user-info strong {
  color: var(--c-text);
  font-size: 12px;
  font-weight: 600;
}

.user-info span {
  color: var(--c-text-muted);
  font-size: 11px;
}

.sidebar.collapsed .brand-copy,
.sidebar.collapsed .collapse-btn,
.sidebar.collapsed .search-box input,
.sidebar.collapsed .section-label,
.sidebar.collapsed .item-text,
.sidebar.collapsed .session-title,
.sidebar.collapsed .delete-btn {
  display: none;
}

.sidebar.collapsed .search-box,
.sidebar.collapsed .menu-item,
.sidebar.collapsed .session-item {
  justify-content: center;
  width: 42px;
  padding: 0;
}

@media (max-width: 900px) {
  .main-panel,
  .sidebar-collapsed .main-panel {
    margin-left: var(--sidebar-w-collapsed);
  }
}
</style>
