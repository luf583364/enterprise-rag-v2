<script setup lang="ts">
import { computed, getCurrentInstance, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight, X } from "@lucide/vue";
import { monthInRange, monthValue, parseDateValue, shiftMonth } from "@/components/ui/calendar";

const props = defineProps<{ startMonth: string; endMonth: string; min: string; max: string; disabled?: boolean }>();
const emit = defineEmits<{ confirm: [start: string, end: string] }>();
const uid = `sales-month-range-${getCurrentInstance()?.uid ?? 0}`;
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const opened = ref(false);
const draftStart = ref("");
const draftEnd = ref("");
const selectingEnd = ref(false);
const cursor = ref("");
const displayYear = ref(Number(props.startMonth.slice(0, 4)));
const position = ref({ left: "12px", top: "12px" });
const allowed = (month: string) => monthInRange(month, props.min, props.max);
const boundsValid = computed(() => allowed(props.min) && allowed(props.max));
const canConfirm = computed(() => !props.disabled && !selectingEnd.value && allowed(draftStart.value)
  && allowed(draftEnd.value) && draftStart.value <= draftEnd.value);
const firstYear = computed(() => Number(props.min.slice(0, 4)));
const lastYear = computed(() => Number(props.max.slice(0, 4)));
const lastPageYear = computed(() => Math.max(firstYear.value, lastYear.value - 1));
const years = computed(() => {
  if (!boundsValid.value) return [];
  const start = Math.max(firstYear.value, Math.min(displayYear.value || firstYear.value, lastPageYear.value));
  return start < lastYear.value ? [start, start + 1] : [start];
});
const monthAt = (year: number, month: number) => `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}`;
const format = (month: string) => month.replace("-", " 年 ") + " 月";
const display = computed(() => `${format(props.startMonth)} — ${format(props.endMonth)}`);
const presets = computed(() => {
  if (!boundsValid.value) return [];
  const year = props.max.slice(0, 4);
  const recent = monthValue(shiftMonth(parseDateValue(`${props.max}-01`)!, -5));
  return [
    { label: "全部数据", start: props.min, end: props.max },
    { label: `${year}全年`, start: `${year}-01`, end: `${year}-12` },
    { label: "上半年", start: `${year}-01`, end: `${year}-06` },
    { label: "下半年", start: `${year}-07`, end: `${year}-12` },
    { label: "最近6个月", start: recent, end: props.max },
  ].map(preset => ({ ...preset, start: preset.start < props.min ? props.min : preset.start, end: preset.end > props.max ? props.max : preset.end }));
});

function chooseRange(start: string, end: string): void {
  if (props.disabled || !allowed(start) || !allowed(end) || start > end) return;
  draftStart.value = start; draftEnd.value = end; selectingEnd.value = false;
}

function pick(month: string): void {
  if (props.disabled || !allowed(month)) return;
  cursor.value = month;
  if (!selectingEnd.value) {
    draftStart.value = month; draftEnd.value = month; selectingEnd.value = true;
  } else {
    chooseRange(month < draftStart.value ? month : draftStart.value, month > draftStart.value ? month : draftStart.value);
  }
}

function revealMonth(month: string): void {
  if (!allowed(month)) return;
  const year = Number(month.slice(0, 4));
  if (!years.value.includes(year)) displayYear.value = year;
  cursor.value = month;
}

function navigateYear(year: number): void {
  if (!Number.isInteger(year) || year < firstYear.value || year > lastPageYear.value) return;
  displayYear.value = year;
  const month = monthAt(year, 1);
  cursor.value = month < props.min ? props.min : month;
}

function changeYear(event: Event): void {
  const input = event.target as HTMLInputElement;
  navigateYear(Number(input.value));
  input.value = String(years.value[0]);
}

function placePanel(): void {
  if (!opened.value || !panel.value || !trigger.value) return;
  const anchor = trigger.value.getBoundingClientRect();
  const rect = panel.value.getBoundingClientRect();
  const viewport = window.visualViewport;
  const x = viewport?.offsetLeft ?? 0, y = viewport?.offsetTop ?? 0;
  const width = viewport?.width ?? window.innerWidth, height = viewport?.height ?? window.innerHeight;
  const top = y + height - anchor.bottom >= rect.height + 20 ? anchor.bottom + 8 : anchor.top - rect.height - 8;
  position.value = {
    left: `${Math.max(x + 12, Math.min(anchor.left, x + width - rect.width - 12))}px`,
    top: `${Math.max(y + 12, Math.min(top, y + height - rect.height - 12))}px`,
  };
}

async function show(): Promise<void> {
  if (props.disabled || !boundsValid.value) return;
  if (opened.value) { close(); return; }
  draftStart.value = props.startMonth; draftEnd.value = props.endMonth; selectingEnd.value = false;
  cursor.value = allowed(props.startMonth) ? props.startMonth : props.min;
  displayYear.value = Number(cursor.value.slice(0, 4));
  opened.value = true;
  await nextTick();
  panel.value?.showPopover();
  placePanel();
  panel.value?.querySelector<HTMLButtonElement>(`[data-month="${cursor.value}"]`)?.focus();
}

function close(restoreFocus = true): void {
  panel.value?.hidePopover(); opened.value = false;
  if (restoreFocus) trigger.value?.focus();
}

function confirm(): void {
  if (!canConfirm.value) return;
  emit("confirm", draftStart.value, draftEnd.value);
  close();
}

async function monthKey(event: KeyboardEvent, month: string): Promise<void> {
  const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -4, ArrowDown: 4, PageUp: -12, PageDown: 12 };
  const next = event.key === "Home" ? `${month.slice(0, 4)}-01` : event.key === "End" ? `${month.slice(0, 4)}-12`
    : event.key in offsets ? monthValue(shiftMonth(parseDateValue(`${month}-01`)!, offsets[event.key])) : "";
  if (!next) return;
  event.preventDefault();
  if (!allowed(next)) return;
  revealMonth(next);
  await nextTick();
  panel.value?.querySelector<HTMLButtonElement>(`[data-month="${next}"]`)?.focus();
}

function panelKey(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    event.preventDefault(); event.stopPropagation(); close();
  } else if (event.key === "Tab") {
    const controls = Array.from(panel.value?.querySelectorAll<HTMLElement>("button:not(:disabled), input:not(:disabled)") ?? []).filter(control => control.tabIndex >= 0);
    const first = controls[0], last = controls.at(-1);
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
  }
}

function onToggle(event: Event): void {
  opened.value = (event as Event & { newState: string }).newState === "open";
}

watch(() => [props.startMonth, props.endMonth, props.min, props.max, props.disabled], () => { if (opened.value) close(false); });
onMounted(() => { window.addEventListener("resize", placePanel); window.addEventListener("scroll", placePanel, true); });
onBeforeUnmount(() => { window.removeEventListener("resize", placePanel); window.removeEventListener("scroll", placePanel, true); });
</script>

<template>
  <div class="sales-month-range">
    <span :id="`${uid}-label`" class="sales-month-range__label">统计月份</span>
    <button ref="trigger" type="button" class="sales-month-range__trigger" :disabled="disabled || !boundsValid"
      :aria-label="`统计月份，${display}`" aria-haspopup="dialog" :aria-expanded="opened" :aria-controls="uid"
      @click="show" @keydown.down.prevent="show">
      <CalendarDays :size="16" aria-hidden="true" /><span>{{ display }}</span><ChevronDown :size="14" aria-hidden="true" />
    </button>
    <Teleport to="body">
      <div :id="uid" ref="panel" popover="auto" role="dialog" class="sales-month-range__panel" :aria-labelledby="`${uid}-title`"
        :aria-describedby="`${uid}-hint`" :style="position" @toggle="onToggle" @keydown="panelKey">
        <header class="sales-month-range__header">
          <div><h2 :id="`${uid}-title`">统计月份</h2><p>当前查询范围：{{ display }}</p></div>
          <button type="button" class="sales-month-range__close" aria-label="关闭月份选择" @click="close()"><X :size="16" /></button>
        </header>
        <div class="sales-month-range__body">
          <div class="sales-month-range__presets" aria-label="快捷选项">
            <button v-for="preset in presets" :key="preset.label" type="button" :disabled="preset.start > preset.end"
              :aria-pressed="!selectingEnd && draftStart === preset.start && draftEnd === preset.end"
              @click="chooseRange(preset.start, preset.end); revealMonth(preset.end)">{{ preset.label }}</button>
          </div>
          <p :id="`${uid}-hint`" class="sales-month-range__hint" aria-live="polite">{{ selectingEnd ? '请选择结束月，可跨年选择；再次点击同月可选择单月。' : '先点击起始月，再点击结束月，可跨年选择。' }}</p>
          <div v-if="lastYear - firstYear > 1" class="sales-month-range__navigation">
            <button type="button" aria-label="显示更早年份" :disabled="years[0] === firstYear"
              @click="navigateYear(Math.max(firstYear, years[0]! - 2))"><ChevronLeft :size="16" /></button>
            <label><span class="sales-month-range__year-label">显示年份</span>
              <input type="number" :value="years[0]" :min="firstYear" :max="lastPageYear" step="1" aria-label="跳转显示年份"
                @change="changeYear" @keydown.enter.prevent="changeYear">
              <span aria-live="polite">— {{ years[1] }} 年</span>
            </label>
            <button type="button" aria-label="显示更晚年份" :disabled="years[0] === lastPageYear"
              @click="navigateYear(Math.min(lastPageYear, years[0]! + 2))"><ChevronRight :size="16" /></button>
          </div>
          <div class="sales-month-range__years">
            <section v-for="year in years" :key="year" :aria-label="`${year}年月份`">
              <h3>{{ year }} 年</h3>
              <div class="sales-month-range__months">
                <button v-for="month in 12" :key="month" type="button" :data-month="monthAt(year, month)"
                  :disabled="!allowed(monthAt(year, month))" :aria-label="`${year}年${month}月`"
                  :aria-pressed="monthAt(year, month) >= draftStart && monthAt(year, month) <= draftEnd"
                  :class="{ 'is-edge': monthAt(year, month) === draftStart || monthAt(year, month) === draftEnd }"
                  :tabindex="cursor === monthAt(year, month) ? 0 : -1" @focus="cursor = monthAt(year, month)"
                  @click="pick(monthAt(year, month))" @keydown="monthKey($event, monthAt(year, month))">{{ month }} 月</button>
              </div>
            </section>
          </div>
        </div>
        <footer class="sales-month-range__footer">
          <div aria-live="polite"><span>待应用区间</span><strong>{{ format(draftStart) }} — {{ selectingEnd ? '请选择结束月' : format(draftEnd) }}</strong></div>
          <div class="sales-month-range__actions"><button type="button" @click="close()">取消更改</button><button type="button" class="sales-month-range__confirm" :disabled="!canConfirm" @click="confirm">确认并查询</button></div>
        </footer>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.sales-month-range { display: grid; gap: var(--sp-2); min-width: 0; }
.sales-month-range__label { color: var(--c-text-sub); font-size: var(--text-label); }
button { display: inline-flex; align-items: center; justify-content: center; gap: var(--sp-2); min-height: 36px; padding: var(--sp-2) var(--sp-3); border: 1px solid var(--c-border); border-radius: var(--r-md); background: var(--c-surface); color: var(--c-text); font: inherit; cursor: pointer; }
button:hover:not(:disabled) { border-color: var(--c-brand); background: var(--c-brand-soft); }
button:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
button:disabled { opacity: .45; cursor: default; }
.sales-month-range__trigger { justify-content: flex-start; min-height: 40px; font-size: var(--text-label); }
.sales-month-range__trigger span { flex: 1; }
.sales-month-range__trigger svg { flex: none; color: var(--c-brand-link); }
.sales-month-range__panel { position: fixed; inset: auto; margin: 0; padding: 0; width: min(640px, calc(100vw - 24px)); max-height: calc(100dvh - 24px); overflow: auto; border: 1px solid var(--c-border-strong); border-radius: var(--r-lg); background: var(--c-surface); color: var(--c-text); box-shadow: 0 12px 36px rgba(var(--c-brand-rgb), .16); font: var(--text-label)/1.5 var(--font-sans); }
.sales-month-range__panel::backdrop { background: transparent; }
.sales-month-range__header { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); padding: var(--sp-4) var(--sp-5); border-bottom: 1px solid var(--c-border); }
h2, h3, p { margin: 0; }
h2 { font-size: var(--text-body); } h3 { margin-bottom: var(--sp-3); font-size: var(--text-body); }
.sales-month-range__header p, .sales-month-range__hint { margin-top: var(--sp-2); color: var(--c-text-sub); font-size: var(--text-caption); }
.sales-month-range__close { flex: none; min-height: 30px; width: 30px; padding: 0; border-color: transparent; }
.sales-month-range__body { padding: var(--sp-4) var(--sp-5); }
.sales-month-range__presets { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
.sales-month-range__presets button { min-height: 32px; font-size: var(--text-caption); }
.sales-month-range__presets [aria-pressed="true"] { border-color: var(--c-brand); color: var(--c-brand-link); background: var(--c-brand-soft); }
.sales-month-range__navigation { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-2); margin-top: var(--sp-3); }
.sales-month-range__navigation > button { padding: var(--sp-1); min-width: 32px; }
.sales-month-range__navigation label { display: flex; align-items: center; gap: var(--sp-2); color: var(--c-text-sub); font-size: var(--text-caption); }
.sales-month-range__navigation input { width: 76px; min-height: 34px; padding: var(--sp-1) var(--sp-2); border: 1px solid var(--c-border); border-radius: var(--r-md); background: var(--c-surface); color: var(--c-text); font: inherit; }
.sales-month-range__navigation input:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
.sales-month-range__years { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--sp-5); margin-top: var(--sp-4); }
.sales-month-range__years section + section { border-left: 1px solid var(--c-border); padding-left: var(--sp-5); }
.sales-month-range__months { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--sp-2); }
.sales-month-range__months button { min-height: 38px; padding-inline: 0; border-color: transparent; font-size: var(--text-label); font-variant-numeric: tabular-nums; }
.sales-month-range__months [aria-pressed="true"] { background: var(--c-brand-soft); color: var(--c-brand-link); }
.sales-month-range__months .is-edge, .sales-month-range__months .is-edge:hover { background: var(--c-brand); color: var(--c-on-brand); font-weight: var(--weight-semibold); }
.sales-month-range__footer { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: var(--sp-4); padding: var(--sp-4) var(--sp-5); border-top: 1px solid var(--c-border); background: var(--c-surface-soft); }
.sales-month-range__footer > div:first-child { display: grid; gap: var(--sp-1); font-size: var(--text-caption); }
.sales-month-range__footer span { color: var(--c-text-sub); }
.sales-month-range__actions { display: flex; flex-wrap: wrap; gap: var(--sp-2); margin-left: auto; }
.sales-month-range__confirm { background: var(--c-brand); border-color: var(--c-brand); color: var(--c-on-brand); }
.sales-month-range__confirm:hover:not(:disabled) { background: var(--c-brand-hover); }
@media (max-width: 540px) {
  .sales-month-range__year-label { display: none; }
  .sales-month-range__years { grid-template-columns: 1fr; }
  .sales-month-range__years section + section { border-left: 0; padding-left: 0; padding-top: var(--sp-3); border-top: 1px solid var(--c-border); }
  .sales-month-range__header, .sales-month-range__body, .sales-month-range__footer { padding: var(--sp-3); }
}
</style>
