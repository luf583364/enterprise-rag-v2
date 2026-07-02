<script setup lang="ts">
import type { ChatSession } from "@/stores/sessions";

withDefaults(defineProps<{
  sessions: ChatSession[];
  activeSessionId: string;
  locked: boolean;
  title: string;
  description: string;
  createLabel?: string;
}>(), {
  createLabel: "新建对话",
});

const emit = defineEmits<{
  create: [];
  select: [sessionId: string];
  remove: [sessionId: string];
}>();
</script>

<template>
  <section class="session-rail" aria-label="会话列表">
    <div class="rail-head">
      <div>
        <strong>{{ title }}</strong>
        <span>{{ description }}</span>
      </div>
      <button type="button" :disabled="locked" :title="createLabel" @click="emit('create')">+</button>
    </div>
    <div class="session-list">
      <button
        v-for="session in sessions"
        :key="session.id"
        type="button"
        class="session-item"
        :class="{ active: session.id === activeSessionId }"
        :disabled="locked && session.id !== activeSessionId"
        @click="emit('select', session.id)"
      >
        <span class="session-title">{{ session.title }}</span>
        <small>{{ new Date(session.createdAt).getTime() === 0 ? "默认会话" : "本地会话" }}</small>
        <span
          v-if="!['default', 'dialogue-default'].includes(session.id)"
          class="remove-btn"
          title="删除会话"
          @click.stop="emit('remove', session.id)"
        >
          ×
        </span>
      </button>
    </div>
    <p v-if="locked" class="lock-note">正在生成，暂时不能切换会话。</p>
  </section>
</template>

<style scoped>
.session-rail {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-height: 0;
  width: 230px;
  border-right: 1px solid rgba(31, 35, 32, 0.08);
  background: rgba(255, 254, 250, 0.78);
  padding: 18px 12px 14px;
}

.rail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.rail-head div {
  min-width: 0;
  display: grid;
  gap: 3px;
}

.rail-head strong {
  color: #242621;
  font-size: 16px;
  font-weight: 800;
}

.rail-head span {
  color: #7b7b72;
  font-size: 12px;
  line-height: 1.4;
}

.rail-head button {
  flex: none;
  width: 30px;
  height: 30px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 9px;
  background: #fffefa;
  color: #2f6d55;
  font-weight: 700;
}

.rail-head button:hover:not(:disabled) {
  background: #edf6f1;
}

.session-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: grid;
  align-content: start;
  gap: 8px;
}

.session-item {
  position: relative;
  display: grid;
  gap: 4px;
  width: 100%;
  min-height: 50px;
  border: 1px solid transparent;
  border-radius: 12px;
  background: transparent;
  color: #555951;
  padding: 9px 34px 9px 10px;
  text-align: left;
}

.session-item:hover:not(:disabled),
.session-item.active {
  border-color: rgba(47, 123, 93, 0.12);
  background: #e8f2ee;
  color: #243d32;
}

.session-title,
.session-item small {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-title {
  font-size: 13px;
  font-weight: 750;
}

.session-item small {
  font-size: 12px;
  color: #8b8b82;
}

.remove-btn {
  position: absolute;
  top: 14px;
  right: 10px;
  display: none;
  width: 20px;
  height: 20px;
  border-radius: 7px;
  color: #8b8b82;
  place-items: center;
  font-size: 16px;
  line-height: 1;
}

.session-item:hover .remove-btn {
  display: grid;
}

.remove-btn:hover {
  background: #f5e9e6;
  color: #9f3f32;
}

.lock-note {
  margin: 0;
  color: #9b6b24;
  font-size: 12px;
  line-height: 1.4;
}
</style>
