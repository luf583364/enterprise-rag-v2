<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Server } from "@lucide/vue";
import glm from "@/assets/providers/glm.svg";
import openai from "@/assets/providers/openai.svg";
import ollama from "@/assets/providers/ollama.svg";
import deepseek from "@/assets/providers/deepseek.svg";
import qwen from "@/assets/providers/qwen.svg";
import doubao from "@/assets/providers/doubao.svg";
import moonshot from "@/assets/providers/moonshot.svg";
import minimax from "@/assets/providers/minimax.svg";
import siliconflow from "@/assets/providers/siliconflow.svg";
import gemini from "@/assets/providers/gemini.svg";
import openrouter from "@/assets/providers/openrouter.svg";
import jina from "@/assets/providers/jina.svg";
import { modelAccessApi } from "@/api/modelAccess";

const props = withDefaults(defineProps<{
  providerKey?: string | null; logoAssetId?: string | null; size?: number; administration?: boolean;
}>(), { providerKey: null, logoAssetId: null, size: 22, administration: false });
const failed = ref(false);
watch(() => [props.providerKey, props.logoAssetId, props.administration], () => { failed.value = false; });
const builtins: Record<string, string> = { glm, openai, ollama, deepseek, qwen, doubao, moonshot, minimax, siliconflow, gemini, openrouter, jina };
const source = computed(() => props.logoAssetId && /^[a-f0-9]{32}$/.test(props.logoAssetId)
  ? (props.administration ? modelAccessApi.logoUrl : modelAccessApi.chatLogoUrl)(props.logoAssetId)
  : builtins[props.providerKey ?? ""]);
</script>

<template>
  <span class="provider-icon" :class="{ monochrome: !logoAssetId && ['openai', 'ollama', 'moonshot'].includes(providerKey ?? '') }" :style="{ width: `${size}px`, height: `${size}px` }" aria-hidden="true">
    <img v-if="source && !failed" :src="source" alt="" @error="failed = true">
    <Server v-else :size="Math.round(size * .68)" />
  </span>
</template>

<style scoped>
.provider-icon { display: inline-flex; flex: none; align-items: center; justify-content: center; overflow: hidden; border-radius: 7px; color: var(--c-text-sub); background: var(--c-surface-2); }
.provider-icon.monochrome { background: #28332f; color: #fff; }
img { display: block; width: 100%; height: 100%; object-fit: contain; }
.monochrome img { width: 76%; height: 76%; }
</style>
