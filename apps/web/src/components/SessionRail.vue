<script setup lang="ts">
import type { ChatSession } from "@/stores/sessions";

defineProps<{
  sessions: ChatSession[];
  activeSessionId: string;
  locked: boolean;
}>();

const emit = defineEmits<{
  create: [];
  select: [sessionId: string];
  remove: [sessionId: string];
}>();
</script>

<template>
  <section class="session-rail" aria-label="Chat sessions">
    <div class="rail-head">
      <span>Sessions</span>
      <button type="button" :disabled="locked" title="New session" @click="emit('create')">+</button>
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
        <span>{{ session.title }}</span>
        <small>{{ session.id === "default" ? "local" : session.id.slice(0, 12) }}</small>
      </button>
    </div>
    <p v-if="locked" class="lock-note">Streaming: session switch is locked.</p>
  </section>
</template>

<style scoped>
.session-rail {
  display: grid;
  align-content: start;
  gap: var(--sp-2);
  min-height: 0;
}

.rail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--c-text-subtle);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.02em;
  text-transform: uppercase;
}

.rail-head button {
  width: 28px;
  height: 28px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-sm);
  background: var(--c-surface);
  color: var(--c-brand);
  font-weight: 700;
}

.session-list {
  display: grid;
  align-content: start;
  gap: 6px;
  overflow-y: auto;
}

.session-item {
  display: grid;
  gap: 2px;
  width: 100%;
  min-height: 46px;
  border: 1px solid transparent;
  border-radius: var(--r-md);
  background: transparent;
  color: var(--c-text-muted);
  padding: 7px 9px;
  text-align: left;
}

.session-item:hover:not(:disabled),
.session-item.active {
  border-color: #bdd0eb;
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.session-item span,
.session-item small {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-item span {
  font-size: 13px;
  font-weight: 600;
}

.session-item small {
  font-size: 11px;
  color: var(--c-text-subtle);
}

.lock-note {
  margin: 0;
  color: var(--c-warning);
  font-size: 12px;
  line-height: 1.4;
}
</style>
