<script setup lang="ts">
import { nextTick, ref, watch } from "vue";

import AppIcon from "@/components/AppIcon.vue";

const props = withDefaults(
  defineProps<{
    modelValue?: string;
    disabled?: boolean;
    busy?: boolean;
    placeholder?: string;
    hint?: string;
  }>(),
  {
    modelValue: "",
    disabled: false,
    busy: false,
    placeholder: "输入你的问题，支持写作、解释、头脑风暴或整理内容...",
    hint: "智能对话不会调用知识库和数据库。",
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
  sendMessage: [message: string];
}>();

const textareaRef = ref<HTMLTextAreaElement | null>(null);

watch(
  () => props.modelValue,
  () => autoResize(),
);

function updateDraft(value: string): void {
  emit("update:modelValue", value);
  autoResize();
}

function autoResize(): void {
  void nextTick(() => {
    const el = textareaRef.value;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 128)}px`;
  });
}

function submit(): void {
  const value = props.modelValue.trim();
  if (!value || props.disabled || props.busy) return;
  emit("sendMessage", value);
  emit("update:modelValue", "");
  autoResize();
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    submit();
  }
}
</script>

<template>
  <footer class="dialogue-composer">
    <form class="composer-card" @submit.prevent="submit">
      <textarea
        ref="textareaRef"
        :value="modelValue"
        :disabled="disabled"
        :placeholder="placeholder"
        @input="updateDraft(($event.target as HTMLTextAreaElement).value)"
        @keydown="onKeydown"
      />
      <div class="composer-bottom">
        <p>{{ hint }}</p>
        <div class="composer-bottom-actions">
          <button
            class="send-btn"
            type="submit"
            :class="{ busy }"
            :disabled="disabled || busy || !modelValue.trim()"
          >
            <AppIcon :name="busy ? 'activity' : 'send'" :size="14" />
            <span>{{ busy ? "处理中" : "发送" }}</span>
          </button>
        </div>
      </div>
    </form>
  </footer>
</template>

<style scoped>
.dialogue-composer {
  flex: none;
  background: transparent;
  padding: 14px 34px 30px;
}

.composer-card {
  width: min(100%, 860px);
  margin: 0 auto;
  border: 1px solid rgba(31, 35, 32, 0.13);
  border-radius: 16px;
  background: #fffefa;
  box-shadow: 0 18px 44px rgba(36, 35, 31, 0.08);
  padding: 16px 18px 12px;
}

.composer-card:focus-within {
  border-color: #2f7b5d;
  box-shadow: 0 0 0 3px rgba(47, 123, 93, 0.12);
}

textarea {
  width: 100%;
  min-height: 64px;
  max-height: 128px;
  border: 0;
  outline: 0;
  resize: none;
  background: transparent;
  color: #242621;
  font-family: inherit;
  font-size: 15px;
  line-height: 1.65;
}

textarea::placeholder {
  color: #a7a39a;
}

.composer-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-top: 1px solid rgba(31, 35, 32, 0.09);
  padding-top: 10px;
}

.composer-bottom p {
  margin: 0;
  color: #8b897f;
  font-size: 13px;
}

.composer-bottom-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
}

.send-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 38px;
  border: 0;
  border-radius: 9px;
  background: #0f8f72;
  color: #ffffff;
  padding: 0 18px;
  font-size: 14px;
  font-weight: 800;
}

.send-btn:hover:not(:disabled) {
  background: #087960;
}

.send-btn:disabled {
  background: #cfd4cf;
}

.send-btn.busy svg {
  animation: send-pulse 1.1s ease-in-out infinite;
}

@keyframes send-pulse {
  50% {
    opacity: 0.42;
  }
}

@media (max-width: 640px) {
  .dialogue-composer {
    padding: 10px 10px 16px;
  }

  .composer-card {
    padding: 14px 14px 12px;
  }

  .composer-bottom {
    align-items: stretch;
    flex-direction: column;
    gap: 10px;
  }

  .composer-bottom p {
    line-height: 1.55;
  }

  .composer-bottom-actions {
    justify-content: flex-end;
    flex-wrap: wrap;
  }
}
</style>
