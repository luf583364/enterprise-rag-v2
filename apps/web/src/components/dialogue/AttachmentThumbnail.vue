<script setup lang="ts">
import { ref, watch } from "vue";
import type { attachmentFormat } from "@/utils/attachmentPresentation";

const props = defineProps<{ format: ReturnType<typeof attachmentFormat>; src?: string; compact?: boolean }>();
const emit = defineEmits<{ imageError: [] }>();
const failed = ref(false);
watch(() => props.src, () => { failed.value = false; });
</script>

<template>
  <span class="file-art" :class="{ compact }" :style="{ '--ink': format.color }" aria-hidden="true">
    <img v-if="src && !failed" :src="src" alt="" @error="failed = true; emit('imageError')">
    <svg v-else viewBox="0 0 56 74" fill="none" stroke-linejoin="round" stroke-linecap="round">
      <path d="M5 3H39L49 13V63H5Q2 63 2 60V6Q2 3 5 3Z" class="paper" />
      <path d="M9 7H39L53 21V66H9Q6 66 6 63V10Q6 7 9 7Z" class="paper" />
      <path d="M39 7V18Q39 21 42 21H53" class="line" />
      <g v-if="format.kind === 'sheet' || format.kind === 'csv'">
        <rect x="12" y="25" width="35" height="28" fill="white" />
        <path d="M12 25H47V32H12Z" fill="var(--ink)" /><path d="M12 40H47V47H12Z" fill="#e5f1e7" />
        <path d="M12 25H47V53H12ZM24 25V53M36 25V53M12 32H47M12 40H47M12 47H47" class="line"/>
      </g>
      <g v-else-if="format.kind === 'word'">
        <path d="M13 23H30" class="accent"/><path d="M13 30H46M13 35H46M13 40H37M13 46H46V56H13ZM30 46V56M13 51H46" class="line"/>
      </g>
      <g v-else-if="format.kind === 'pdf'">
        <path d="M13 24H31" class="accent"/><rect x="13" y="31" width="33" height="15" rx="1.5" fill="#e4e1de"/>
        <path d="M13 51H46M13 56H37" class="line"/>
      </g>
      <g v-else-if="format.kind === 'slides'">
        <path d="M13 24H32" class="accent"/><rect x="13" y="31" width="33" height="22" rx="2" class="line"/>
        <path d="M18 49V45M27 49V41M36 49V37" stroke="#d9cabe" stroke-width="5"/>
      </g>
      <g v-else-if="format.kind === 'archive'">
        <path d="M27 12V42" stroke="#baa995" stroke-width="5" stroke-dasharray="2 3"/>
        <rect x="24" y="42" width="6" height="11" rx="3" stroke="var(--ink)" stroke-width="2"/>
      </g>
      <g v-else-if="format.kind === 'image'">
        <rect x="13" y="27" width="33" height="26" rx="2" class="line"/><circle cx="22" cy="34" r="3" fill="var(--ink)"/>
        <path d="M14 50L25 40L30 44L36 37L45 47" stroke="var(--ink)" stroke-width="2"/>
      </g>
      <g v-else>
        <path v-if="format.kind === 'log'" d="M14 24L19 29L14 34M23 34H29" stroke="var(--ink)" stroke-width="2.4"/>
        <path v-else-if="format.kind === 'markdown'" d="M17 23L15 33M23 23L21 33M13 26H26M13 30H25M30 28H44" stroke="var(--ink)" stroke-width="2"/>
        <path v-else d="M14 27H31" class="accent"/>
        <path d="M14 39H45M14 45H40M14 51H32" class="line"/>
      </g>
    </svg>
    <span class="format-tag">{{ format.badge }}</span>
  </span>
</template>

<style scoped>
.file-art { position: relative; display: inline-grid; place-items: center; width: 56px; height: 74px; flex: none; }
.file-art svg, .file-art img { width: 100%; height: 100%; }
.file-art img { object-fit: contain; border: var(--border-width) solid var(--c-border); border-radius: 4px; background: var(--c-surface); box-sizing: border-box; }
.paper { fill: #fffdfa; stroke: #cfc5b9; stroke-width: 1; }
.line { stroke: #d3cfc9; stroke-width: 1.1; }
.accent { stroke: var(--ink); stroke-width: 2.8; }
.format-tag { position: absolute; bottom: 0; left: 0; padding: 2px 4px; border-radius: 3px; color: #fff; background: var(--ink); font: 600 10px/1.2 var(--font-sans); }
.compact { width: 38px; height: 48px; }
.compact .format-tag { font-size: 8px; padding: 1px 3px; }
</style>
