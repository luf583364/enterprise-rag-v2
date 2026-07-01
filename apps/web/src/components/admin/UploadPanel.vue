<script setup lang="ts">
import { ref } from "vue";

defineProps<{
  kbSelected: boolean;
  uploading: boolean;
}>();

const emit = defineEmits<{
  upload: [payload: { file: File; docCompany: string }];
}>();

const fileInput = ref<HTMLInputElement | null>(null);
const selectedFile = ref<File | null>(null);
const docCompany = ref("");

function pickFile(event: Event): void {
  const input = event.target as HTMLInputElement;
  selectedFile.value = input.files?.[0] ?? null;
}

function submit(): void {
  if (!selectedFile.value) {
    return;
  }
  emit("upload", { file: selectedFile.value, docCompany: docCompany.value.trim() });
  selectedFile.value = null;
  docCompany.value = "";
  if (fileInput.value) {
    fileInput.value.value = "";
  }
}
</script>

<template>
  <form class="upload-panel" @submit.prevent="submit">
    <div>
      <strong>Upload</strong>
      <span>.xlsx / .docx / .pdf / .txt / .md</span>
    </div>
    <input ref="fileInput" type="file" :disabled="!kbSelected || uploading" @change="pickFile">
    <input
      v-model="docCompany"
      type="text"
      :disabled="!kbSelected || uploading"
      placeholder="doc_company optional"
    >
    <button type="submit" :disabled="!kbSelected || !selectedFile || uploading">
      {{ uploading ? "Uploading" : "Upload" }}
    </button>
  </form>
</template>

<style scoped>
.upload-panel {
  display: grid;
  grid-template-columns: minmax(150px, 1fr) minmax(180px, 1.5fr) minmax(160px, 1fr) auto;
  gap: var(--sp-2);
  align-items: center;
  padding: var(--sp-3);
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
}

.upload-panel div {
  display: grid;
  gap: 2px;
}

.upload-panel strong {
  color: var(--c-text);
  font-size: 14px;
}

.upload-panel span {
  color: var(--c-text-subtle);
  font-size: 12px;
}

input {
  min-width: 0;
  height: 36px;
  border: 1px solid var(--c-border-strong);
  border-radius: var(--r-sm);
  background: var(--c-surface);
  padding: 7px 9px;
  color: var(--c-text);
}

input[type="file"] {
  padding: 6px;
}

button {
  min-height: 36px;
  border: 1px solid var(--c-brand);
  border-radius: var(--r-sm);
  background: var(--c-brand);
  color: #fff;
  padding: 0 14px;
  font-weight: 700;
}

button:disabled {
  border-color: var(--c-border-strong);
  background: #b8c1cc;
}

@media (max-width: 1000px) {
  .upload-panel {
    grid-template-columns: 1fr;
  }
}
</style>
