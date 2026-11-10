<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Server } from "@lucide/vue";
import glm from "@/assets/providers/glm.png";
import openai from "@/assets/providers/openai.svg";
import ollama from "@/assets/providers/ollama.svg";
import deepseek from "@/assets/providers/deepseek.svg";
import qwen from "@/assets/providers/qwen.png";
import doubao from "@/assets/providers/doubao.png";
import moonshot from "@/assets/providers/moonshot.svg";
import minimax from "@/assets/providers/minimax.svg";
import siliconflow from "@/assets/providers/siliconflow.svg";
import gemini from "@/assets/providers/gemini.svg";
import openrouter from "@/assets/providers/openrouter.svg";
import jina from "@/assets/providers/jina.png";
import { modelAccessApi } from "@/api/modelAccess";

const props = withDefaults(defineProps<{
  providerKey?: string | null; logoAssetId?: string | null; size?: number; administration?: boolean;
}>(), { providerKey: null, logoAssetId: null, size: 22, administration: false });
const failed = ref(false);
watch(() => [props.providerKey, props.logoAssetId, props.administration], () => { failed.value = false; });
const builtins: Record<string, string> = { glm, openai, ollama, deepseek, qwen, doubao, moonshot, minimax, siliconflow, gemini, openrouter, jina };
const uploadedLogoId = computed(() => /^[a-f0-9]{32}$/.test(props.logoAssetId ?? "") ? props.logoAssetId : null);
const source = computed(() => uploadedLogoId.value
  ? (props.administration ? modelAccessApi.logoUrl : modelAccessApi.chatLogoUrl)(uploadedLogoId.value)
  : builtins[props.providerKey ?? ""]);
</script>

<template>
  <span class="provider-icon" :class="{ dark: !uploadedLogoId && ['openai', 'moonshot'].includes(providerKey ?? ''), openai: !uploadedLogoId && providerKey === 'openai' }" :style="{ width: `${size}px`, height: `${size}px` }" aria-hidden="true">
    <img v-if="source && !failed" :src="source" alt="" @error="failed = true">
    <Server v-else :size="Math.round(size * .68)" />
  </span>
</template>

<style scoped>
.provider-icon { display: inline-flex; flex: none; align-items: center; justify-content: center; overflow: hidden; border: var(--border-width) solid var(--c-border); border-radius: var(--r-lg); color: var(--c-text-sub); background: var(--c-surface); }
.provider-icon.dark { background: #111; color: #fff; border-color: #111; }
img { display: block; width: 76%; height: 76%; object-fit: contain; }
.provider-icon.dark img { width: 84%; height: 84%; }
.provider-icon.openai img { width: 92%; height: 92%; }
</style>
