<script setup lang="ts">
withDefaults(defineProps<{
  state?: "default" | "thinking" | "retrieving" | "done";
}>(), { state: "default" });
</script>

<template>
  <img class="assistant-avatar" :data-avatar-state="state" src="/dhe-launcher-icon.png" alt="DHE 助手" width="28" height="28" />
</template>

<style scoped>
.assistant-avatar {
  display: block;
  flex: none;
  width: 28px;
  height: 28px;
  object-fit: contain;
}
.assistant-avatar[data-avatar-state="thinking"] { animation: avatar-thinking 1.8s ease-in-out infinite; }
.assistant-avatar[data-avatar-state="retrieving"] { animation: avatar-retrieving 1.2s ease-in-out infinite; }
.assistant-avatar[data-avatar-state="done"] { animation: avatar-done .6s ease-out; }
@keyframes avatar-thinking { 50% { opacity: .72; } }
@keyframes avatar-retrieving { 50% { transform: translateY(-2px); } }
@keyframes avatar-done { 50% { transform: scale(1.08); } }
@media (prefers-reduced-motion: reduce) {
  .assistant-avatar { animation: none !important; }
}
</style>
