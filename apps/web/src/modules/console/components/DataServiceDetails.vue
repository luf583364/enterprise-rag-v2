<script setup lang="ts">
import ConsoleDialog from "./ConsoleDialog.vue";

defineProps<{ title: string; preview: boolean }>();
const emit = defineEmits<{ close: [] }>();
</script>

<template>
  <ConsoleDialog :title="title" size="drawer" close-label="关闭详情" @close="emit('close')">
    <div class="detail-content" role="region" aria-label="详情内容" tabindex="0">
      <p v-if="preview" class="detail-notice">演示数据 · 待连接真实服务</p>
      <slot />
    </div>
  </ConsoleDialog>
</template>

<style scoped>
.detail-content:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 4px; }
.detail-notice { margin: 0 0 20px; padding: 12px; background: var(--c-info-soft); border-radius: var(--r-md); }
</style>
