<script setup lang="ts">
import { computed, reactive, watch } from "vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { localDate } from "@/components/ui/calendar";

const props = defineProps<{ modelValue: string; disabled: boolean }>();
const emit = defineEmits<{ "update:modelValue": [value: string] }>();
const now = new Date();
const [year, month, day, hour, minute] = props.modelValue.split(/[- T:]/);
const parts = reactive({
  year: Number(year) || now.getFullYear(), month: Number(month) || now.getMonth() + 1,
  day: Number(day) || null, hour: hour === undefined ? 23 : Number(hour), minute: minute === undefined ? 59 : Number(minute),
});
const pad = (n: number) => String(n).padStart(2, "0");
function options(start: number, end: number, suffix: string) {
  return Array.from({ length: end - start + 1 }, (_, i) => ({ value: start + i, label: pad(start + i) + suffix }));
}
const years = computed(() => options(now.getFullYear(), Math.min(9999, parts.year + 10), "年"));
const months = options(1, 12, "月");
const lastDay = computed(() => localDate(parts.year, parts.month, 0).getDate());
const days = computed(() => options(1, lastDay.value, "日"));
const hours = options(0, 23, "时");
const minutes = options(0, 59, "分");

watch(parts, () => {
  if (parts.day && parts.day > lastDay.value) parts.day = null;
  emit("update:modelValue", parts.day
    ? `${parts.year}-${pad(parts.month)}-${pad(parts.day)}T${pad(parts.hour)}:${pad(parts.minute)}`
    : "");
});
</script>

<template>
  <div class="expiry" role="group" aria-label="截止时间（本地时间）">
    <span>截止时间（本地时间）</span>
    <div class="parts">
      <AppSelect v-model="parts.year" aria-label="截止年份" :options="years" :disabled="disabled" />
      <AppSelect v-model="parts.month" aria-label="截止月份" :options="months" :disabled="disabled" />
      <AppSelect v-model="parts.day" aria-label="截止日" placeholder="选日" :options="days" :disabled="disabled" />
      <AppSelect v-model="parts.hour" aria-label="截止小时" :options="hours" :disabled="disabled" />
      <AppSelect v-model="parts.minute" aria-label="截止分钟" :options="minutes" :disabled="disabled" />
    </div>
  </div>
</template>

<style scoped>
.expiry { display: grid; gap: 7px; min-width: 0; max-width: 100%; font-size: var(--text-label); }
.parts { display: flex; flex-wrap: wrap; gap: 4px; }
.parts > * { width: auto; }
</style>
