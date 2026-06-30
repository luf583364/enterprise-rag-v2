<script setup lang="ts">
import { ref } from "vue";

import type { AdminKb } from "@/types/admin";

defineProps<{
  kbs: AdminKb[];
  selectedKbId: string | null;
}>();

const emit = defineEmits<{
  select: [kbId: string];
  create: [kb: { kb_id: string; name: string }];
}>();

const newKbId = ref("");
const newKbName = ref("");

function submit(): void {
  if (!newKbId.value.trim()) {
    return;
  }
  emit("create", { kb_id: newKbId.value.trim(), name: newKbName.value.trim() || newKbId.value.trim() });
  newKbId.value = "";
  newKbName.value = "";
}
</script>

<template>
  <section class="col">
    <h2>知识库</h2>
    <ul class="kb-list">
      <li
        v-for="kb in kbs"
        :key="kb.kb_id"
        :class="{ active: kb.kb_id === selectedKbId }"
        @click="emit('select', kb.kb_id)"
      >
        <span class="kb-name">{{ kb.name }}</span>
        <span class="kb-count">{{ kb.file_count }}</span>
      </li>
      <li v-if="!kbs.length" class="empty">暂无知识库</li>
    </ul>
    <form class="create" @submit.prevent="submit">
      <input v-model="newKbId" placeholder="kb_id">
      <input v-model="newKbName" placeholder="名称（可选）">
      <button type="submit">新建</button>
    </form>
  </section>
</template>

<style scoped>
.col {
  display: flex;
  flex-direction: column;
  min-width: 0;
  border-right: 1px solid #e1e5ec;
  padding: 0.75rem;
}
h2 {
  margin: 0 0 0.6rem;
  font-size: 0.9rem;
}
.kb-list {
  list-style: none;
  margin: 0;
  padding: 0;
  flex: 1;
  overflow-y: auto;
}
.kb-list li {
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.4rem 0.5rem;
  border-radius: 6px;
  cursor: pointer;
  font-size: 0.85rem;
}
.kb-list li.active {
  background: #e8eefc;
}
.kb-list li.empty {
  color: #8a93a3;
  cursor: default;
}
.kb-count {
  color: #6b7585;
  font-size: 0.75rem;
}
.create {
  display: grid;
  gap: 0.35rem;
  margin-top: 0.6rem;
}
.create input {
  padding: 0.35rem 0.5rem;
  border: 1px solid #d4dae3;
  border-radius: 6px;
  font-size: 0.82rem;
}
.create button {
  padding: 0.4rem;
  border: 0;
  border-radius: 6px;
  background: #2f6df6;
  color: #fff;
  cursor: pointer;
}
</style>
