<script setup lang="ts">
import { computed, ref } from "vue";
import { RouterView, useRoute } from "vue-router";

import { useResizableRail } from "@/composables/useResizableRail";
import ConsoleSidebar from "@/modules/console/layout/ConsoleSidebar.vue";
import type { ConsoleAreaId } from "@/modules/console/nav";
import "@/modules/console/styles/console.css";

const collapsed = ref(false);
const route = useRoute();
const mock = import.meta.env.VITE_AI_CONSOLE_MOCK === "true";
const hideWorkspaceSidebar = computed(() => route.meta.hideConsoleSidebar === true);
const consoleArea = computed<ConsoleAreaId>(() =>
  route.meta.consoleArea === "governance" ? "governance" : "operations",
);
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 240,
  minWidth: 208,
  maxWidth: 320,
});

function resizeWorkspaceRail(event: KeyboardEvent): void {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  event.preventDefault();
  workspaceRail.resizeBy(event.key === "ArrowLeft" ? -16 : 16);
}
</script>

<template>
  <div class="ai-console" :style="workspaceRail.style.value">
    <div class="shell">
      <ConsoleSidebar
        v-if="!hideWorkspaceSidebar"
        :area="consoleArea"
        :collapsed="collapsed"
        @toggle="collapsed = !collapsed"
      />
      <div
        v-if="!hideWorkspaceSidebar && !collapsed"
        class="console-rail-resizer"
        role="separator"
        tabindex="0"
        aria-label="调整二级侧边栏宽度"
        aria-orientation="vertical"
        :aria-valuemin="208"
        :aria-valuemax="320"
        :aria-valuenow="workspaceRail.width.value"
        title="拖拽或使用左右方向键调整二级侧边栏宽度"
        @keydown="resizeWorkspaceRail"
        @pointerdown="workspaceRail.startResize"
      />
      <div class="main">
        <div v-if="mock" class="mock-banner">演示数据：当前结果未连接真实后端。</div>
        <main class="content"><RouterView /></main>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ai-console {
  width: 100%;
  min-height: 100%;
}

.shell {
  display: flex;
  min-height: 100%;
  background: var(--console-page-bg);
}

.main {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  min-height: 100%;
}

.content {
  flex: 1;
  min-width: 0;
  overflow: visible;
  padding: var(--console-page-padding);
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
}

.console-rail-resizer:hover::after {
  background: rgba(47, 109, 85, 0.34);
}

.mock-banner {
  padding: 7px var(--console-page-padding);
  color: var(--console-warning);
  background: var(--console-warning-soft);
  border-bottom: 1px solid var(--console-border);
  font-size: 12px;
}
</style>
