<script setup lang="ts">
import { computed, ref } from "vue";
import { RouterView, useRoute } from "vue-router";

import ConsoleSidebar from "@/modules/console/layout/ConsoleSidebar.vue";
import ConsoleTopbar from "@/modules/console/layout/ConsoleTopbar.vue";
import { useResizableRail } from "@/composables/useResizableRail";
import { useAuthStore } from "@/stores/auth";
import "@/modules/console/styles/console.css";

const collapsed = ref(false);
const route = useRoute();
const auth = useAuthStore();
const keyDraft = ref("");
const mock = import.meta.env.VITE_AI_CONSOLE_MOCK === "true";
const hideWorkspaceSidebar = computed(() => route.meta.hideConsoleSidebar === true);
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 300,
  minWidth: 220,
  maxWidth: 460,
});

function unlock(): void {
  if (keyDraft.value.trim()) {
    auth.setApiKey(keyDraft.value.trim());
  }
}
</script>

<template>
  <div class="ai-console" :style="workspaceRail.style.value">
    <!-- Runs inside the same AppShell as every other module: AppShell's
         PrimarySidebar stays visible and reachable here, ConsoleSidebar is
         the module's own WorkspaceSidebar (Trace/Bad Case/experiments/etc). -->
    <div class="shell">
      <ConsoleSidebar
        v-if="!hideWorkspaceSidebar"
        :collapsed="collapsed"
        @toggle="collapsed = !collapsed"
      />
      <div
        v-if="!hideWorkspaceSidebar && !collapsed"
        class="console-rail-resizer"
        role="separator"
        aria-orientation="vertical"
        title="拖拽调整运行观测侧边栏宽度"
        @pointerdown="workspaceRail.startResize"
      />
      <div class="main">
        <ConsoleTopbar />
        <div v-if="mock" class="mock-banner">演示数据：当前结果未连接真实后端。</div>

        <!-- Admin gate: the console + its /api/admin & /api/observability calls
             need a valid X-API-Key (backend require_api_key). No key → key-entry
             screen, scoped to the content area so navigation stays usable. -->
        <div v-if="!mock && !auth.hasUsableApiKey" class="gate">
          <form class="gate-card" @submit.prevent="unlock">
            <h1>AI 企业知识与数据平台</h1>
            <p>控制台需要管理员 API Key（X-API-Key）</p>
            <input v-model="keyDraft" type="password" placeholder="输入 API Key" autocomplete="off">
            <button type="submit" :disabled="!keyDraft.trim()">进入控制台</button>
          </form>
        </div>
        <main v-else class="content"><RouterView /></main>
      </div>
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  height: 100vh;
  min-height: 0;
  background: var(--console-page-bg);
  overflow: hidden;
}
.console-rail-resizer {
  position: relative;
  z-index: 3;
  flex: 0 0 8px;
  width: 8px;
  cursor: col-resize;
}
.console-rail-resizer::after {
  content: "";
  position: absolute;
  top: 12px;
  bottom: 12px;
  left: 3px;
  width: 2px;
  border-radius: 999px;
  background: transparent;
}
.console-rail-resizer:hover::after {
  background: rgba(47, 109, 85, 0.34);
}
.main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  min-height: 0;
}
.content {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  padding: var(--console-page-padding);
}
.mock-banner {
  padding: 7px var(--console-page-padding);
  background: var(--console-warning-soft);
  color: var(--console-warning);
  font-size: 12px;
  border-bottom: 1px solid var(--console-border);
}
.gate {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: center;
  min-height: 480px;
  background: var(--console-page-bg);
}
.gate-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 340px;
  padding: 32px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: 14px;
  box-shadow: 0 4px 20px rgba(31, 31, 26, 0.06);
}
.gate-card h1 {
  margin: 0;
  font-size: 18px;
  color: var(--console-text-primary);
}
.gate-card p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 13px;
}
.gate-card input {
  height: 40px;
  padding: 0 12px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  font-size: 14px;
}
.gate-card button {
  height: 40px;
  border: 0;
  border-radius: 8px;
  background: var(--console-primary);
  color: #fff;
  font-size: 14px;
}
.gate-card button:disabled {
  background: var(--console-border-strong);
}
</style>
