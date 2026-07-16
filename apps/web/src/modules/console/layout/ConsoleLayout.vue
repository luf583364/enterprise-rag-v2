<script setup lang="ts">
import { computed, ref } from "vue";
import { RouterView, useRoute } from "vue-router";

import { useResizableRail } from "@/composables/useResizableRail";
import ConsoleSidebar from "@/modules/console/layout/ConsoleSidebar.vue";
import ConsoleTopbar from "@/modules/console/layout/ConsoleTopbar.vue";
import "@/modules/console/styles/console.css";

const collapsed = ref(false);
const route = useRoute();
const mock = import.meta.env.VITE_AI_CONSOLE_MOCK === "true";
const hideWorkspaceSidebar = computed(() => route.meta.hideConsoleSidebar === true);
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 300,
  minWidth: 220,
  maxWidth: 460,
});
</script>

<template>
  <div class="ai-console" :style="workspaceRail.style.value">
    <div class="shell">
      <ConsoleSidebar v-if="!hideWorkspaceSidebar" :collapsed="collapsed" @toggle="collapsed = !collapsed" />
      <div v-if="!hideWorkspaceSidebar && !collapsed" class="console-rail-resizer" role="separator" aria-orientation="vertical" title="拖拽调整控制台侧边栏宽度" @pointerdown="workspaceRail.startResize" />
      <div class="main">
        <ConsoleTopbar />
        <div v-if="mock" class="mock-banner">演示数据：当前结果未连接真实后端。</div>
        <main class="content"><RouterView /></main>
      </div>
    </div>
  </div>
</template>

<style scoped>
.shell { display: flex; height: 100vh; min-height: 0; overflow: hidden; background: var(--console-page-bg); }.main { display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; }.content { flex: 1; min-width: 0; min-height: 0; overflow: auto; padding: var(--console-page-padding); }.console-rail-resizer { position: relative; z-index: 3; flex: 0 0 8px; width: 8px; cursor: col-resize; }.console-rail-resizer::after { content: ""; position: absolute; top: 12px; bottom: 12px; left: 3px; width: 2px; border-radius: 999px; }.console-rail-resizer:hover::after { background: rgba(47,109,85,.34); }.mock-banner { padding: 7px var(--console-page-padding); border-bottom: 1px solid var(--console-border); background: var(--console-warning-soft); color: var(--console-warning); font-size: 12px; }
</style>
