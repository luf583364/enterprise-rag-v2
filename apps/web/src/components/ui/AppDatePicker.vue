<script setup lang="ts">
import { computed, getCurrentInstance, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { CalendarDays, Check, ChevronDown, ChevronLeft, ChevronRight, Clock3, X } from "@lucide/vue";
import { dateValue, localDate, monthDays, monthInRange, monthValue, parseDateValue, shiftMonth, validTime, weekRange } from "./calendar";

const props = withDefaults(defineProps<{
  modelValue?: string;
  withTime?: boolean;
  monthOnly?: boolean;
  weekOnly?: boolean;
  min?: string;
  max?: string;
  ariaLabel?: string;
  placeholder?: string;
  disabled?: boolean;
  invalid?: boolean;
  id?: string;
}>(), {
  modelValue: "", withTime: false, monthOnly: false, min: "", max: "", ariaLabel: "日期", placeholder: "",
  disabled: false, invalid: false, id: undefined,
});
const emit = defineEmits<{ "update:modelValue": [value: string] }>();
const uid = `date-picker-${getCurrentInstance()?.uid ?? 0}`;
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const opened = ref(false);
const choosingMonth = ref(false);
const selected = ref("");
const cursor = ref(localDate(2000, 0, 1));
const hour = ref("00");
const minute = ref("00");
const position = ref({ left: "12px", top: "12px" });
const today = ref("");
const yearInput = ref("2000");
const title = computed(() => props.weekOnly ? "选择整周" : props.monthOnly ? "选择月份" : props.withTime ? "选择日期与时间" : "选择日期");
function weekLabel(value: string) {
  const date = parseDateValue(value);
  if (!date) return "";
  const { start, end } = weekRange(date);
  return `${start} 至 ${end}`;
}
const display = computed(() => {
  if (props.weekOnly) return weekLabel(props.modelValue);
  return props.monthOnly && props.modelValue ? `${props.modelValue.replace("-", " 年 ")} 月` : props.modelValue.replace("T", "  ");
});
const monthTitle = computed(() => `${cursor.value.getFullYear()} 年 ${cursor.value.getMonth() + 1} 月`);
const weeks = computed(() => {
  const days = monthDays(cursor.value);
  return Array.from({ length: 6 }, (_, i) => days.slice(i * 7, i * 7 + 7));
});
const timeValid = computed(() => !props.withTime || validTime(hour.value, minute.value));
const yearValid = computed(() => /^\d{1,4}$/.test(yearInput.value) && Number(yearInput.value) >= 1);
const dateInRange = (date: Date) => date.getFullYear() >= 1 && date.getFullYear() <= 9999;
const monthWeeks = computed(() => weeks.value.flatMap(week => {
  const inMonth = week.find(day => day.getMonth() === cursor.value.getMonth());
  if (!inMonth || !dateInRange(week[0]) || !dateInRange(week[6])) return [];
  return [{ ...weekRange(inMonth), inMonth }];
}));
const monthAllowed = (value: string) => monthInRange(value, props.min, props.max);
const canCommit = computed(() => Boolean(selected.value && timeValid.value
  && (props.monthOnly ? monthAllowed(selected.value.slice(0, 7)) : !choosingMonth.value)));
const monthSelected = (month: number) => props.monthOnly
  ? selected.value.slice(0, 7) === monthValue(localDate(Number(yearInput.value), month, 1))
  : Number(yearInput.value) === cursor.value.getFullYear() && month === cursor.value.getMonth();
const yearAvailable = (year: number) => Array.from({ length: 12 }, (_, month) =>
  monthAllowed(monthValue(localDate(year, month, 1)))).some(Boolean);

function boundedMonth(date: Date): Date {
  const value = monthValue(date);
  if (props.min && value < props.min) return parseDateValue(`${props.min}-01`) ?? date;
  if (props.max && value > props.max) return parseDateValue(`${props.max}-01`) ?? date;
  return date;
}

function seedDraft(): void {
  const now = new Date();
  today.value = dateValue(now);
  const parsed = parseDateValue(props.monthOnly ? `${props.modelValue}-01` : props.modelValue);
  const initial = parsed ?? localDate(now.getFullYear(), now.getMonth(), now.getDate());
  cursor.value = props.monthOnly ? boundedMonth(initial) : initial;
  selected.value = parsed ? dateValue(parsed) : "";
  hour.value = parsed && props.modelValue.includes("T") ? props.modelValue.slice(11, 13) : String(now.getHours()).padStart(2, "0");
  minute.value = parsed && props.modelValue.includes("T") ? props.modelValue.slice(14, 16) : String(now.getMinutes()).padStart(2, "0");
  yearInput.value = String(cursor.value.getFullYear());
  choosingMonth.value = props.monthOnly;
}

function placePanel(): void {
  if (!opened.value || !panel.value || !trigger.value) return;
  const anchor = trigger.value.getBoundingClientRect();
  const rect = panel.value.getBoundingClientRect();
  const viewport = window.visualViewport;
  const x = viewport?.offsetLeft ?? 0;
  const y = viewport?.offsetTop ?? 0;
  const width = viewport?.width ?? window.innerWidth;
  const height = viewport?.height ?? window.innerHeight;
  const below = y + height - anchor.bottom;
  const top = below >= rect.height + 20 ? anchor.bottom + 8 : anchor.top - rect.height - 8;
  position.value = {
    left: `${Math.max(x + 12, Math.min(anchor.left, x + width - rect.width - 12))}px`,
    top: `${Math.max(y + 12, Math.min(top, y + height - rect.height - 12))}px`,
  };
}

async function focusDay(): Promise<void> {
  await nextTick();
  const selector = props.monthOnly ? `[data-month="${monthValue(cursor.value)}"]`
    : props.weekOnly ? `[data-week="${weekRange(cursor.value).start}"]` : `[data-date="${dateValue(cursor.value)}"]`;
  panel.value?.querySelector<HTMLButtonElement>(selector)?.focus();
}

async function show(): Promise<void> {
  if (props.disabled) return;
  if (opened.value) { close(); return; }
  seedDraft();
  opened.value = true;
  await nextTick();
  panel.value?.showPopover();
  placePanel();
  await focusDay();
}

function close(restoreFocus = true): void {
  panel.value?.hidePopover();
  opened.value = false;
  if (restoreFocus) trigger.value?.focus();
}

function commit(clear = false): void {
  if (!clear && !canCommit.value) return;
  const time = `${hour.value.padStart(2, "0")}:${minute.value.padStart(2, "0")}`;
  emit("update:modelValue", clear ? "" : props.monthOnly ? selected.value.slice(0, 7) : selected.value + (props.withTime ? `T${time}` : ""));
  close();
}

function pick(date: Date): void {
  if (!dateInRange(date)) return;
  selected.value = props.weekOnly ? weekRange(date).start : dateValue(date);
  cursor.value = date;
  void focusDay();
}

function navigateMonth(delta: number): void {
  const next = shiftMonth(cursor.value, delta);
  if (dateInRange(next)) cursor.value = next;
}

function selectMonth(month: number): void {
  if (!yearValid.value) return;
  const first = localDate(Number(yearInput.value), month, 1);
  if (props.monthOnly) {
    if (!monthAllowed(monthValue(first))) return;
    selected.value = dateValue(first);
    cursor.value = first;
    void focusDay();
    return;
  }
  const last = localDate(first.getFullYear(), month + 1, 0).getDate();
  cursor.value = localDate(first.getFullYear(), month, Math.min(cursor.value.getDate(), last));
  choosingMonth.value = false;
  void focusDay();
}

function navigateYear(delta: number): void {
  const year = Number(yearInput.value) + delta;
  if (!yearAvailable(year)) return;
  cursor.value = boundedMonth(localDate(year, cursor.value.getMonth(), 1));
  yearInput.value = String(cursor.value.getFullYear());
}

function monthKey(event: KeyboardEvent): void {
  if (!props.monthOnly) return;
  const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -4, ArrowDown: 4, PageUp: -12, PageDown: 12 };
  const next = event.key === "Home" || event.key === "End"
    ? localDate(cursor.value.getFullYear(), event.key === "Home" ? 0 : 11, 1)
    : event.key in offsets ? shiftMonth(cursor.value, offsets[event.key]) : null;
  if (!next) return;
  event.preventDefault();
  if (!monthAllowed(monthValue(next))) return;
  cursor.value = next;
  yearInput.value = String(next.getFullYear());
  void focusDay();
}

function pickToday(): void {
  if (props.monthOnly) {
    if (!monthAllowed(today.value.slice(0, 7))) return;
    yearInput.value = today.value.slice(0, 4);
    selectMonth(Number(today.value.slice(5, 7)) - 1);
  } else {
    choosingMonth.value = false;
    pick(parseDateValue(today.value)!);
  }
}

function dayKey(event: KeyboardEvent): void {
  const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
  const current = cursor.value;
  let next: Date;
  if (event.key in offsets) next = localDate(current.getFullYear(), current.getMonth(), current.getDate() + offsets[event.key]);
  else if (event.key === "PageUp" || event.key === "PageDown") next = shiftMonth(current, (event.key === "PageUp" ? -1 : 1) * (event.shiftKey ? 12 : 1));
  else if (event.key === "Home" || event.key === "End") {
    const weekday = (current.getDay() + 6) % 7;
    next = localDate(current.getFullYear(), current.getMonth(), current.getDate() - weekday + (event.key === "End" ? 6 : 0));
  } else return;
  event.preventDefault();
  if (!dateInRange(next)) return;
  cursor.value = next;
  void focusDay();
}

function panelKey(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    close();
  } else if (event.key === "Tab") {
    const controls = Array.from(panel.value?.querySelectorAll<HTMLElement>("button:not(:disabled), input:not(:disabled)") ?? [])
      .filter((element) => element.tabIndex >= 0 && element.getClientRects().length);
    const first = controls[0];
    const last = controls.at(-1);
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
  }
}

function onToggle(event: Event): void {
  opened.value = (event as Event & { newState: string }).newState === "open";
}

watch(() => props.disabled, (disabled) => { if (disabled && opened.value) close(false); });
watch(() => props.modelValue, () => { if (opened.value) seedDraft(); });
watch(choosingMonth, async (choosing) => {
  if (choosing) yearInput.value = String(cursor.value.getFullYear());
  await nextTick();
  placePanel();
  if (choosing) panel.value?.querySelector<HTMLInputElement>(".date-picker__year input")?.focus();
});
onMounted(() => {
  window.addEventListener("resize", placePanel);
  document.addEventListener("scroll", placePanel, true);
  window.visualViewport?.addEventListener("resize", placePanel);
  window.visualViewport?.addEventListener("scroll", placePanel);
});
onBeforeUnmount(() => {
  window.removeEventListener("resize", placePanel);
  document.removeEventListener("scroll", placePanel, true);
  window.visualViewport?.removeEventListener("resize", placePanel);
  window.visualViewport?.removeEventListener("scroll", placePanel);
});
</script>

<template>
  <div class="date-picker">
    <button
      :id="id" ref="trigger" class="date-picker__trigger" type="button"
      :class="{ 'is-empty': !modelValue, 'is-open': opened, 'is-invalid': invalid }"
      :disabled="disabled" :aria-label="`${ariaLabel}，${display || '未选择'}`"
      aria-haspopup="dialog" :aria-expanded="opened" :aria-controls="uid" :aria-invalid="invalid || undefined"
      @click="show" @keydown.down.prevent="show"
    >
      <CalendarDays :size="16" aria-hidden="true" />
      <span>{{ display || placeholder || (weekOnly ? '请选择统计周' : monthOnly ? '请选择月份' : withTime ? '请选择日期与时间' : '请选择日期') }}</span>
      <ChevronDown :size="14" aria-hidden="true" />
    </button>
    <Teleport to="body" :disabled="!!trigger?.closest('dialog')">
      <div
        :id="uid" ref="panel" class="date-picker__panel" popover="auto" role="dialog"
        :class="{ 'is-month-only': monthOnly, 'is-week-only': weekOnly }"
        :aria-label="`${ariaLabel} · ${title}`" :style="position" @toggle="onToggle" @keydown="panelKey"
      >
        <header class="date-picker__header">
          <h3 v-if="monthOnly" aria-live="polite">{{ yearInput }} 年</h3>
          <div v-else><span v-if="!weekOnly" class="date-picker__eyebrow">{{ ariaLabel }}</span><h3>{{ title }}</h3></div>
          <div class="date-picker__header-actions">
            <template v-if="monthOnly">
              <button type="button" class="date-picker__icon" aria-label="上一年" :disabled="!yearAvailable(Number(yearInput) - 1)" @click="navigateYear(-1)"><ChevronLeft :size="16" /></button>
              <button type="button" class="date-picker__icon" aria-label="下一年" :disabled="!yearAvailable(Number(yearInput) + 1)" @click="navigateYear(1)"><ChevronRight :size="16" /></button>
            </template>
            <button type="button" class="date-picker__icon" aria-label="关闭日历" @click="close()"><X :size="16" /></button>
          </div>
        </header>
        <div class="date-picker__body">
          <div v-if="!monthOnly" class="date-picker__navigation">
            <button type="button" class="date-picker__month" :aria-expanded="choosingMonth" @click="choosingMonth = !choosingMonth">
              <span aria-live="polite">{{ monthTitle }}</span><ChevronDown :size="14" />
            </button>
            <div v-if="!choosingMonth" class="date-picker__arrows">
              <button type="button" class="date-picker__icon" aria-label="上个月" :disabled="!dateInRange(shiftMonth(cursor, -1))" @click="navigateMonth(-1)"><ChevronLeft :size="17" /></button>
              <button type="button" class="date-picker__icon" aria-label="下个月" :disabled="!dateInRange(shiftMonth(cursor, 1))" @click="navigateMonth(1)"><ChevronRight :size="17" /></button>
            </div>
          </div>
          <template v-if="choosingMonth">
            <label v-if="!monthOnly" class="date-picker__year">年份<input :value="yearInput" type="number" min="1" max="9999" inputmode="numeric" :aria-invalid="!yearValid" @input="yearInput = ($event.target as HTMLInputElement).value"></label>
            <div class="date-picker__months">
              <button
                v-for="month in 12" :key="month" type="button"
                :disabled="!yearValid || (monthOnly && !monthAllowed(monthValue(localDate(Number(yearInput), month - 1, 1))))"
                :class="{ 'is-selected': monthSelected(month - 1) }"
                :data-month="monthOnly ? monthValue(localDate(Number(yearInput), month - 1, 1)) : undefined"
                :aria-label="monthOnly ? `${yearInput}年${month}月` : undefined"
                :aria-pressed="monthOnly ? monthSelected(month - 1) : undefined"
                :tabindex="monthOnly ? (month === cursor.getMonth() + 1 ? 0 : -1) : undefined"
                @click="selectMonth(month - 1)" @keydown="monthKey"
              >
                {{ month }} 月
              </button>
            </div>
            <p v-if="!yearValid" class="date-picker__error" role="alert">请输入 1–9999 之间的年份。</p>
          </template>
          <div v-else-if="weekOnly" class="date-picker__week-options" role="group" aria-label="统计周（周一至周日）">
            <button
              v-for="week in monthWeeks" :key="week.start" type="button"
              :data-week="week.start" :aria-pressed="selected === week.start" @click="pick(week.inMonth)"
            >
              {{ week.start }} 至 {{ week.end }}
              <Check :size="16" aria-hidden="true" />
            </button>
          </div>
          <div v-else class="date-picker__calendar" role="grid" :aria-label="monthTitle">
            <div class="date-picker__week" role="row"><span v-for="day in ['一', '二', '三', '四', '五', '六', '日']" :key="day" role="columnheader">{{ day }}</span></div>
            <div v-for="(week, i) in weeks" :key="i" class="date-picker__week" role="row">
              <div v-for="day in week" :key="dateValue(day)" role="gridcell" :aria-selected="selected === dateValue(day)">
                <button
                  type="button" class="date-picker__day" :data-date="dateValue(day)" :disabled="!dateInRange(day)"
                  :class="{ 'is-outside': day.getMonth() !== cursor.getMonth(), 'is-today': dateValue(day) === today, 'is-selected': dateValue(day) === selected }"
                  :aria-label="`${day.getFullYear()}年${day.getMonth() + 1}月${day.getDate()}日`"
                  :aria-current="dateValue(day) === today ? 'date' : undefined"
                  :tabindex="dateValue(day) === dateValue(cursor) ? 0 : -1" @click="pick(day)" @keydown="dayKey"
                >
                  {{ day.getDate() }}
                </button>
              </div>
            </div>
          </div>
          <div v-if="withTime && !choosingMonth" class="date-picker__time">
            <span><Clock3 :size="15" aria-hidden="true" />时间</span>
            <div><input :value="hour" aria-label="小时" type="number" min="0" max="23" inputmode="numeric" :aria-invalid="!timeValid" :aria-describedby="!timeValid ? `${uid}-error` : undefined" @input="hour = ($event.target as HTMLInputElement).value"><b aria-hidden="true">:</b><input :value="minute" aria-label="分钟" type="number" min="0" max="59" inputmode="numeric" :aria-invalid="!timeValid" :aria-describedby="!timeValid ? `${uid}-error` : undefined" @input="minute = ($event.target as HTMLInputElement).value"></div>
            <small>24 小时制</small>
          </div>
          <p v-if="!timeValid && !choosingMonth" :id="`${uid}-error`" class="date-picker__error" role="alert">小时为 0–23，分钟为 0–59。</p>
          <div class="date-picker__selection">
            <span v-if="monthOnly" class="date-picker__range">{{ min || max ? `${min || '不限'} — ${max || '不限'}` : '选择所需月份' }}</span>
            <span v-else-if="weekOnly">周一至周日</span>
            <span v-else>{{ selected || '尚未选择日期' }}</span>
            <button type="button" :disabled="monthOnly && !monthAllowed(today.slice(0, 7))" @click="pickToday">{{ weekOnly ? '本周' : monthOnly ? '本月' : '今天' }}</button>
          </div>
        </div>
        <footer class="date-picker__footer">
          <button type="button" class="date-picker__clear" @click="commit(true)">清空</button>
          <button type="button" class="date-picker__cancel" @click="close()">取消</button>
          <button type="button" class="date-picker__confirm" :disabled="!canCommit" @click="commit()"><Check :size="14" />确定</button>
        </footer>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.date-picker { min-width: 0; width: 100%; }
.date-picker__trigger { display: flex; align-items: center; gap: 9px; width: 100%; min-height: var(--control-height); padding: 8px 11px; border: var(--border-width) solid var(--c-border); border-radius: var(--r-md); background: var(--c-surface); color: var(--c-text); font-size: var(--text-caption); font-weight: var(--weight-medium); text-align: left; }
.date-picker__trigger > span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-variant-numeric: tabular-nums; }
.date-picker__trigger svg { flex: none; color: var(--c-brand-link); }
.date-picker__trigger.is-empty { color: var(--c-text-sub); }
.date-picker__trigger:hover:not(:disabled), .date-picker__trigger.is-open { border-color: var(--c-brand-link); background: var(--c-surface-soft); }
.date-picker__trigger.is-open { box-shadow: 0 0 0 3px var(--c-brand-soft); }
.date-picker__trigger.is-invalid { border-color: var(--c-danger); }
.date-picker__trigger:disabled { opacity: .5; cursor: not-allowed; }
.date-picker__panel { position: fixed; inset: auto; margin: 0; width: min(336px, calc(100vw - 24px)); max-height: calc(100dvh - 24px); overflow: auto; padding: 0; border: 0; border-radius: var(--r-lg); background: var(--c-surface); color: var(--c-text); box-shadow: var(--elevation-panel); font: var(--weight-regular) var(--text-label)/1.5 var(--font-sans); }
.date-picker__panel::backdrop { background: transparent; }
.date-picker__panel button { font: inherit; }
.date-picker__week-options { display: grid; gap: var(--sp-1); }
.date-picker__week-options button { display: flex; align-items: center; justify-content: space-between; min-height: 36px; padding: var(--sp-2) var(--sp-3); border: 0; border-radius: var(--r-md); background: transparent; color: var(--c-text); font-variant-numeric: tabular-nums; cursor: pointer; }
.date-picker__week-options button:hover { background: var(--c-surface-hover); }
.date-picker__week-options button[aria-pressed="true"] { background: var(--c-brand-soft); color: var(--c-brand-link); }
.date-picker__header { display: flex; align-items: center; justify-content: space-between; padding: 16px 18px 13px; border-bottom: var(--border-width) solid var(--c-border); background: var(--c-surface); }
.date-picker__eyebrow { color: var(--c-brand-link); font-size: var(--text-caption); }
.date-picker__header h3 { margin: 3px 0 0; font-size: var(--text-chat); font-weight: var(--weight-semibold); letter-spacing: .02em; }
.date-picker__header-actions { display: flex; align-items: center; gap: var(--sp-1); }
.date-picker__icon { display: inline-grid; place-items: center; width: 30px; height: 30px; padding: 0; border: 0; border-radius: var(--r-md); background: transparent; color: var(--c-text-sub); }
.date-picker__icon:hover:not(:disabled) { color: var(--c-brand-link); background: var(--c-brand-soft); }
.date-picker__icon:disabled { opacity: .35; }
.date-picker__body { padding: 12px 16px 0; }
.date-picker__navigation { display: flex; align-items: center; justify-content: space-between; margin-bottom: 9px; }
.date-picker__month { display: flex; align-items: center; gap: 7px; border: 0; padding: 6px 4px; border-radius: 6px; background: transparent; color: var(--c-text); font-weight: 700 !important; }
.date-picker__month:hover { color: var(--c-brand-link); background: var(--c-brand-soft); }
.date-picker__arrows { display: flex; gap: 3px; }
.date-picker__week { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 2px; }
.date-picker__week [role="columnheader"] { padding: 4px 0 8px; color: var(--c-text-sub); text-align: center; font-size: var(--text-caption); }
.date-picker__week [role="gridcell"] { display: grid; place-items: center; }
.date-picker__day { width: 100%; height: 35px; margin-bottom: 2px; border: 1px solid transparent; border-radius: var(--r-md); background: transparent; color: var(--c-text); font-variant-numeric: tabular-nums; }
.date-picker__day.is-outside { color: var(--c-text-muted); }
.date-picker__day.is-today { border-color: var(--c-brand-link); color: var(--c-brand-link); font-weight: var(--weight-semibold); }
.date-picker__day:hover:not(:disabled) { background: var(--c-brand-soft); color: var(--c-brand-link); }
.date-picker__day.is-selected, .date-picker__day.is-selected:hover { border-color: var(--c-brand-link); background: var(--c-brand); color: var(--c-on-brand); font-weight: var(--weight-semibold); }
.date-picker__day:disabled { visibility: hidden; }
.date-picker__time { display: flex; align-items: center; gap: 12px; margin-top: 12px; padding: 12px 0; border-top: var(--border-width) solid var(--c-border); }
.date-picker__time > span { display: flex; align-items: center; gap: 6px; color: var(--c-text-sub); }
.date-picker__time > div { display: flex; align-items: center; gap: 6px; }
.date-picker__time b { font-weight: var(--weight-medium); color: var(--c-text-muted); }
.date-picker__panel input { padding-inline: 6px; font-variant-numeric: tabular-nums; }
.date-picker__time input { width: 52px; text-align: center; }
.date-picker__time small { margin-left: auto; color: var(--c-text-sub); font-size: var(--text-caption); }
.date-picker__selection { display: flex; align-items: center; justify-content: space-between; min-height: 40px; color: var(--c-text-sub); font-size: var(--text-caption); }
.date-picker__selection button { padding: 4px 8px; border: 0; border-radius: 5px; background: transparent; color: var(--c-brand-link); }
.date-picker__selection button:hover { background: var(--c-brand-soft); }
.date-picker__footer { display: flex; gap: 8px; align-items: center; padding: 12px 16px; border-top: var(--border-width) solid var(--c-border); }
.date-picker__footer button { display: inline-flex; align-items: center; justify-content: center; gap: 5px; min-height: 34px; padding: 6px 13px; border: var(--border-width) solid var(--c-border); border-radius: var(--r-md); }
.date-picker__clear { margin-right: auto; padding-left: 0 !important; border-color: transparent !important; background: transparent; color: var(--c-text-sub); }
.date-picker__cancel { background: var(--c-surface); color: var(--c-text); }
.date-picker__footer .date-picker__confirm { background: var(--c-brand); border-color: var(--c-brand-link); color: var(--c-on-brand); }
.date-picker__confirm:hover:not(:disabled) { background: var(--c-brand-hover); }
.date-picker__confirm:disabled { opacity: .45; }
.date-picker__months { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; padding: 10px 0 16px; }
.date-picker__months button { min-height: 40px; border: var(--border-width) solid var(--c-border); border-radius: var(--r-md); background: var(--c-surface); color: var(--c-text); }
.date-picker__months button:hover:not(:disabled), .date-picker__months .is-selected { border-color: var(--c-brand-link); background: var(--c-brand-soft); color: var(--c-brand-link); }
.date-picker__months button:disabled, .date-picker__selection button:disabled { opacity: .38; cursor: not-allowed; }
.date-picker__panel.is-week-only { width: max-content; max-width: calc(100vw - 24px); }
.is-week-only .date-picker__header,
.is-week-only .date-picker__footer { padding: var(--sp-2) var(--sp-4); }
.is-week-only .date-picker__header h3 { margin: 0; font-size: var(--text-body); }
.is-week-only .date-picker__body { padding: var(--sp-2) var(--sp-2) 0; }
.is-week-only .date-picker__navigation { margin-bottom: var(--sp-1); }
.is-week-only .date-picker__month,
.is-week-only .date-picker__week-options button,
.is-week-only .date-picker__selection { padding-inline: var(--sp-2); }
.is-week-only .date-picker__week-options button { gap: var(--sp-2); text-align: left; }
.is-week-only .date-picker__selection { gap: var(--sp-1); }
.is-week-only .date-picker__selection button,
.is-week-only .date-picker__week-options svg { flex-shrink: 0; }
.is-week-only .date-picker__week-options button[aria-pressed="false"] svg { visibility: hidden; }
.date-picker__panel.is-month-only { width: min(288px, calc(100vw - 24px)); border-color: var(--c-border); border-radius: var(--r-lg); background: var(--c-surface); box-shadow: var(--elevation-panel); }
.is-month-only .date-picker__header { padding: var(--sp-3) var(--sp-4) var(--sp-2); border-bottom: 0; background: transparent; }
.is-month-only .date-picker__header h3 { margin: 0; font-size: var(--text-body); letter-spacing: 0; font-variant-numeric: tabular-nums; }
.is-month-only .date-picker__header-actions { gap: 0; }
.is-month-only .date-picker__icon { width: 28px; height: 28px; border-radius: var(--r-sm); }
.is-month-only .date-picker__body { padding: 0 var(--sp-4); }
.is-month-only .date-picker__months { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--sp-2); padding: var(--sp-2) 0; }
.is-month-only .date-picker__months button { min-height: 36px; border-color: transparent; border-radius: var(--r-sm); background: transparent; font-size: var(--text-label); font-variant-numeric: tabular-nums; cursor: pointer; }
.is-month-only .date-picker__months button:hover:not(:disabled) { background: var(--c-brand-soft); color: var(--c-brand-link); }
.is-month-only .date-picker__months .is-selected, .is-month-only .date-picker__months .is-selected:hover { border-color: var(--c-brand); background: var(--c-brand); color: var(--c-on-brand); font-weight: var(--weight-semibold); }
.is-month-only .date-picker__selection { min-height: 36px; gap: var(--sp-2); }
.date-picker__range { color: var(--c-text-sub); font-size: var(--text-caption); font-variant-numeric: tabular-nums; }
.is-month-only .date-picker__footer { gap: var(--sp-2); padding: var(--sp-2) var(--sp-4) var(--sp-3); }
.is-month-only .date-picker__footer button { min-height: 30px; padding: var(--sp-1) var(--sp-2); border-radius: var(--r-sm); font-size: var(--text-caption); cursor: pointer; }
.is-month-only .date-picker__cancel { border-color: transparent; background: transparent; color: var(--c-text-sub); }
.is-month-only .date-picker__cancel:hover { background: var(--c-surface-hover); color: var(--c-text); }
.date-picker__panel button:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
.date-picker__year { display: flex; align-items: center; justify-content: space-between; padding: 8px 0; color: var(--c-text-sub); }
.date-picker__year input { width: 112px; }
.date-picker__error { margin: 0 0 8px; color: var(--c-danger); font-size: var(--text-caption); }
</style>
