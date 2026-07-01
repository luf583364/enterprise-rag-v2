<script setup lang="ts">
import { computed, watch } from "vue";
import { RouterLink, RouterView, useRoute } from "vue-router";

import SessionRail from "@/components/SessionRail.vue";
import { useAuthStore } from "@/stores/auth";
import { useChatStore } from "@/stores/chat";
import { useSessionsStore } from "@/stores/sessions";

const auth = useAuthStore();
const chat = useChatStore();
const sessions = useSessionsStore();
const route = useRoute();

const navItems = [
  { to: "/", label: "Chat", hint: "Document + DB QA" },
  { to: "/knowledge", label: "Knowledge", hint: "KB and files" },
  { to: "/console", label: "Console", hint: "Observability + flywheel" },
] as const;

const isChatRoute = computed(() => route.path === "/");
const keyState = computed(() => (auth.hasUsableApiKey ? "API key ready" : "Admin key required"));

watch(
  () => sessions.activeSessionId,
  (sessionId) => {
    chat.selectSession(sessionId);
  },
  { immediate: true },
);

function createSession(): void {
  const session = sessions.createSession();
  chat.selectSession(session.id);
}

function selectSession(sessionId: string): void {
  if (sessions.selectSession(sessionId, chat.isStreaming)) {
    chat.selectSession(sessionId);
  }
}
</script>

<template>
  <div class="app-shell">
    <aside class="app-sidebar">
      <div class="brand">
        <strong>Enterprise RAG</strong>
        <span>V2 control plane</span>
      </div>

      <nav class="primary-nav" aria-label="Main navigation">
        <RouterLink
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          :class="{ active: route.path === item.to || route.path.startsWith(`${item.to}/`) }"
        >
          <span>{{ item.label }}</span>
          <small>{{ item.hint }}</small>
        </RouterLink>
      </nav>

      <SessionRail
        v-if="isChatRoute"
        :sessions="sessions.sessions"
        :active-session-id="sessions.activeSessionId"
        :locked="chat.isStreaming"
        @create="createSession"
        @select="selectSession"
        @remove="sessions.deleteSession($event, chat.isStreaming)"
      />

      <div class="key-panel">
        <label for="api-key">X-API-Key</label>
        <input
          id="api-key"
          :value="auth.apiKey"
          type="password"
          autocomplete="off"
          placeholder="Required for admin routes"
          @input="auth.setApiKey(($event.target as HTMLInputElement).value)"
        >
        <div class="key-state" :class="{ ready: auth.hasUsableApiKey }">{{ keyState }}</div>
      </div>
    </aside>

    <main class="app-main">
      <RouterView />
    </main>
  </div>
</template>

<style scoped>
.app-shell {
  display: grid;
  grid-template-columns: var(--sidebar-w) minmax(0, 1fr);
  min-height: 100vh;
  background: var(--c-bg);
}

.app-sidebar {
  position: sticky;
  top: 0;
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr) auto;
  gap: var(--sp-4);
  height: 100vh;
  border-right: 1px solid var(--c-border);
  background: var(--c-surface);
  padding: var(--sp-4);
}

.brand {
  display: grid;
  gap: 3px;
  min-height: 52px;
  align-content: center;
}

.brand strong {
  color: var(--c-brand);
  font-size: 17px;
}

.brand span {
  color: var(--c-text-subtle);
  font-size: 12px;
}

.primary-nav {
  display: grid;
  gap: 7px;
}

.nav-item {
  display: grid;
  gap: 2px;
  min-height: 52px;
  border-radius: var(--r-md);
  color: var(--c-text-muted);
  padding: 8px 10px;
  text-decoration: none;
}

.nav-item:hover,
.nav-item.active {
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.nav-item span {
  font-size: 14px;
  font-weight: 800;
}

.nav-item small {
  color: var(--c-text-subtle);
  font-size: 11px;
}

.key-panel {
  display: grid;
  gap: 7px;
  border-top: 1px solid var(--c-border);
  padding-top: var(--sp-4);
}

.key-panel label {
  color: var(--c-text-subtle);
  font-size: 12px;
  font-weight: 700;
}

.key-panel input {
  min-width: 0;
  border: 1px solid var(--c-border-strong);
  border-radius: var(--r-sm);
  padding: 8px 9px;
}

.key-panel input:focus {
  border-color: var(--c-brand);
  outline: 2px solid rgba(31, 74, 133, 0.15);
}

.key-state {
  color: var(--c-warning);
  font-size: 12px;
}

.key-state.ready {
  color: var(--c-success);
}

.app-main {
  min-width: 0;
  min-height: 100vh;
}

@media (max-width: 880px) {
  .app-shell {
    grid-template-columns: 1fr;
  }

  .app-sidebar {
    position: static;
    height: auto;
    grid-template-rows: auto;
  }
}
</style>
