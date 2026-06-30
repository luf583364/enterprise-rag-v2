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
  remove: [kb: AdminKb];
}>();

const newKbId = ref("");
const newKbName = ref("");

function submit(): void {
  const kbId = newKbId.value.trim();
  if (!kbId) {
    return;
  }
  emit("create", { kb_id: kbId, name: newKbName.value.trim() || kbId });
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
        <span class="kb-id">{{ kb.kb_id }}</span>
        <span class="kb-count">{{ kb.file_count }}</span>
        <button type="button" title="删除知识库" @click.stop="emit('remove', kb)">×</button>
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
  border-right: 1px solid #dfe5ee;
  background: #f7f9fc;
  padding: 0.75rem;
}
h2 {
  margin: 0 0 0.6rem;
  font-size: 0.88rem;
  color: #1d2635;
}
.kb-list {
  flex: 1;
  overflow-y: auto;
  list-style: none;
  margin: 0;
  padding: 0;
}
.kb-list li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 0.15rem 0.45rem;
  align-items: center;
  padding: 0.48rem 0.5rem;
  border: 1px solid transparent;
  border-radius: 6px;
  cursor: pointer;
  font-size: 0.82rem;
}
.kb-list li.active {
  border-color: #91b0f8;
  background: #e9f0ff;
}
.kb-list li.empty {
  display: block;
  color: #7c8798;
  cursor: default;
}
.kb-name,
.kb-id {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kb-name {
  color: #263246;
  font-weight: 600;
}
.kb-id {
  color: #7c8798;
  font-size: 0.72rem;
}
.kb-count {
  grid-column: 2;
  grid-row: 1 / span 2;
  color: #596579;
  font-size: 0.76rem;
}
.kb-list button {
  grid-column: 3;
  grid-row: 1 / span 2;
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: #7c8798;
  cursor: pointer;
}
.kb-list button:hover {
  background: #f3d8d4;
  color: #a33b2f;
}
.create {
  display: grid;
  gap: 0.35rem;
  margin-top: 0.6rem;
}
.create input {
  padding: 0.35rem 0.5rem;
  border: 1px solid #ccd5e2;
  border-radius: 5px;
  font-size: 0.82rem;
}
.create button {
  padding: 0.42rem;
  border: 0;
  border-radius: 5px;
  background: #2d66d8;
  color: #fff;
  cursor: pointer;
}
</style>
