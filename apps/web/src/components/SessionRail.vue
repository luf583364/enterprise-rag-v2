<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { MoreHorizontal, Pencil, Plus, Trash2 } from "@lucide/vue";
import type { ChatSession } from "@/stores/sessions";

const props = withDefaults(defineProps<{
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
  rename: [sessionId: string, title: string];
  remove: [sessionId: string];
}>();

const railRef = ref<HTMLElement | null>(null);
const openMenuSessionId = ref<string | null>(null);

function toggleMenu(sessionId: string): void {
  openMenuSessionId.value = openMenuSessionId.value === sessionId ? null : sessionId;
}

function requestRename(session: ChatSession): void {
  openMenuSessionId.value = null;
  const nextTitle = window.prompt("重命名会话", session.title);
  if (nextTitle === null) {
    return;
  }
  emit("rename", session.id, nextTitle);
}

function requestDelete(session: ChatSession): void {
  openMenuSessionId.value = null;
  const confirmed = window.confirm(`确定删除会话“${session.title}”吗？此操作不会影响其他模块的会话。`);
  if (!confirmed) {
    return;
  }
  emit("remove", session.id);
}

function formatSessionTime(session: ChatSession): string {
  const time = new Date(session.createdAt);
  if (time.getTime() === 0) {
    return "默认会话";
  }
  return time.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function onDocumentPointerDown(event: PointerEvent): void {
  const target = event.target as Node | null;
  if (!target || railRef.value?.contains(target)) {
    return;
  }
  openMenuSessionId.value = null;
}

onMounted(() => {
  document.addEventListener("pointerdown", onDocumentPointerDown);
});

onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", onDocumentPointerDown);
});
</script>

<template>
  <section ref="railRef" class="session-rail" aria-label="会话列表">
    <div class="rail-head">
      <div>
        <strong>{{ title }}</strong>
        <span>{{ description }}</span>
      </div>
      <button type="button" :disabled="locked" :title="createLabel" @click="emit('create')">
        <Plus :size="16" />
      </button>
    </div>

    <div class="session-list">
      <article
        v-for="session in props.sessions"
        :key="session.id"
        class="session-item"
        :class="{ active: session.id === activeSessionId, 'menu-open': openMenuSessionId === session.id }"
      >
        <button
          type="button"
          class="session-main"
          :disabled="locked && session.id !== activeSessionId"
          @click="emit('select', session.id)"
        >
          <span class="session-title">{{ session.title }}</span>
          <small>{{ formatSessionTime(session) }}</small>
        </button>

        <div class="session-actions">
          <button
            type="button"
            class="more-btn"
            :disabled="locked"
            aria-label="更多会话操作"
            :aria-expanded="openMenuSessionId === session.id"
            @click.stop="toggleMenu(session.id)"
          >
            <MoreHorizontal :size="16" />
          </button>

          <div v-if="openMenuSessionId === session.id" class="session-menu" @click.stop>
            <button type="button" @click="requestRename(session)">
              <Pencil :size="14" />
              <span>重命名会话</span>
            </button>
            <button type="button" class="danger" @click="requestDelete(session)">
              <Trash2 :size="14" />
              <span>删除会话</span>
            </button>
          </div>
        </div>
      </article>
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
  display: grid;
  place-items: center;
  flex: none;
  width: 30px;
  height: 30px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 9px;
  background: #fffefa;
  color: #2f6d55;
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
  display: block;
  width: 100%;
  min-height: 58px;
  border: 1px solid transparent;
  border-radius: 12px;
  background: transparent;
  color: #555951;
  transition: border-color 0.14s ease, background 0.14s ease;
}

.session-item:hover,
.session-item.active,
.session-item.menu-open {
  border-color: rgba(47, 123, 93, 0.12);
  background: #e8f2ee;
  color: #243d32;
}

.session-main {
  display: grid;
  gap: 4px;
  width: 100%;
  min-width: 0;
  min-height: 56px;
  border: 0;
  background: transparent;
  color: inherit;
  padding: 9px 42px 9px 10px;
  text-align: left;
}

.session-main:disabled {
  cursor: not-allowed;
  opacity: 0.62;
}

.session-title,
.session-main small {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-title {
  font-size: 13px;
  font-weight: 750;
}

.session-main small {
  font-size: 12px;
  color: #8b8b82;
}

.session-actions {
  position: absolute;
  top: 15px;
  right: 9px;
  z-index: 2;
}

.more-btn {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 1px solid rgba(31, 35, 32, 0.1);
  border-radius: 8px;
  background: rgba(255, 254, 250, 0.86);
  color: #667066;
  opacity: 0;
  transform: translateX(2px);
  transition: opacity 0.14s ease, transform 0.14s ease, background 0.14s ease;
}

.session-item:hover .more-btn,
.session-item.menu-open .more-btn,
.more-btn:focus-visible {
  opacity: 1;
  transform: translateX(0);
}

.more-btn:hover:not(:disabled) {
  border-color: rgba(47, 123, 93, 0.22);
  background: #fffefa;
  color: #2f6d55;
}

.session-menu {
  position: static;
  display: grid;
  gap: 4px;
  margin: -2px 8px 8px;
  padding: 6px;
  border: 1px solid rgba(31, 35, 32, 0.1);
  border-radius: 10px;
  background: rgba(255, 254, 250, 0.9);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.72);
}

.session-menu button {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #3f423b;
  padding: 0 10px;
  font-size: 13px;
  font-weight: 700;
  text-align: left;
}

.session-menu button:hover {
  background: #edf6f1;
}

.session-menu button.danger {
  color: #a95549;
}

.session-menu button.danger:hover {
  background: #f8ebe7;
  color: #8f3e35;
}

.lock-note {
  margin: 0;
  color: #9b6b24;
  font-size: 12px;
  line-height: 1.4;
}
</style>
