<script setup lang="ts">
import AppIcon from "@/components/AppIcon.vue";

defineProps<{
  bound: boolean;
  title: string;
  subtitle: string;
  feedback?: string;
}>();

const emit = defineEmits<{
  clear: [];
  switchKb: [];
  openKnowledge: [];
}>();
</script>

<template>
  <header class="context-bar" :class="{ bound }">
    <div class="context-left">
      <span class="status-dot" :class="{ active: bound }" aria-hidden="true" />
      <div class="context-copy">
        <strong>{{ title }}</strong>
        <span>{{ feedback || subtitle }}</span>
      </div>
    </div>

    <div class="context-actions">
      <button class="switch-action" type="button" @click="emit('switchKb')">
        <AppIcon name="book" :size="14" />
        <span>{{ bound ? "切换知识库" : "选择知识库" }}</span>
      </button>
      <button class="text-action" type="button" @click="emit('openKnowledge')">知识库管理</button>
      <button v-if="bound" class="text-action muted" type="button" @click="emit('clear')">清除绑定</button>
    </div>
  </header>
</template>

<style scoped>
.context-bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  min-height: 64px;
  border-bottom: 1px solid rgba(31, 35, 32, 0.08);
  background: rgba(255, 254, 250, 0.92);
  padding: 12px 18px;
  z-index: 3;
}

.context-left {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.status-dot {
  flex: none;
  width: 9px;
  height: 9px;
  border-radius: 999px;
  background: #b69249;
  box-shadow: 0 0 0 4px rgba(182, 146, 73, 0.12);
}

.status-dot.active {
  background: #2f9f73;
  box-shadow: 0 0 0 4px rgba(47, 159, 115, 0.12);
}

.context-copy {
  min-width: 0;
  display: grid;
  gap: 2px;
}

.context-copy strong,
.context-copy span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.context-copy strong {
  color: #242621;
  font-size: 16px;
  font-weight: 800;
}

.context-copy span {
  color: #77776f;
  font-size: 13px;
}

.context-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.switch-action,
.text-action {
  min-height: 32px;
  border-radius: 8px;
  padding: 0 12px;
  font-size: 13px;
  font-weight: 700;
}

.switch-action {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  background: #fffefa;
  color: #242621;
}

.switch-action:hover {
  background: #edf6f1;
  border-color: rgba(47, 123, 93, 0.28);
}

.text-action {
  border: 0;
  background: transparent;
  color: #2f6d55;
}

.text-action:hover {
  background: #edf6f1;
}

.text-action.muted {
  color: #9b988f;
  font-weight: 600;
}

@media (max-width: 900px) {
  .context-bar {
    align-items: flex-start;
    flex-direction: column;
    padding: 12px 14px;
  }

  .context-actions {
    flex-wrap: wrap;
  }
}
</style>
