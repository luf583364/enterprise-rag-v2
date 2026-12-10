const pad = (value: number) => String(value).padStart(2, "0");

// Calendar arithmetic stays in local civil time; callers retain their ISO conversion.
export function localDate(year: number, month: number, day: number): Date {
  const date = new Date(0);
  date.setFullYear(year, month, day);
  date.setHours(12, 0, 0, 0);
  return date;
}

export function dateValue(date: Date): string {
  return `${String(date.getFullYear()).padStart(4, "0")}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function parseDateValue(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?)?$/.exec(value);
  if (!match) return null;
  const [, year, month, day, hour, minute] = match;
  const date = localDate(Number(year), Number(month) - 1, Number(day));
  if (Number(year) < 1 || dateValue(date) !== value.slice(0, 10)) return null;
  if (hour !== undefined && (Number(hour) > 23 || Number(minute) > 59)) return null;
  return date;
}

export function monthValue(date: Date): string {
  return dateValue(date).slice(0, 7);
}

export function weekRange(date: Date) {
  const monday = date.getDate() - (date.getDay() + 6) % 7;
  return {
    start: dateValue(localDate(date.getFullYear(), date.getMonth(), monday)),
    end: dateValue(localDate(date.getFullYear(), date.getMonth(), monday + 6)),
  };
}

export function monthInRange(value: string, min = "", max = ""): boolean {
  return Boolean(parseDateValue(`${value}-01`)
    && (!min || (parseDateValue(`${min}-01`) && value >= min))
    && (!max || (parseDateValue(`${max}-01`) && value <= max)));
}

export function shiftMonth(date: Date, delta: number): Date {
  const start = localDate(date.getFullYear(), date.getMonth() + delta, 1);
  const lastDay = localDate(start.getFullYear(), start.getMonth() + 1, 0).getDate();
  return localDate(start.getFullYear(), start.getMonth(), Math.min(date.getDate(), lastDay));
}

export function monthDays(date: Date): Date[] {
  const first = localDate(date.getFullYear(), date.getMonth(), 1);
  const offset = (first.getDay() + 6) % 7;
  return Array.from({ length: 42 }, (_, index) => localDate(
    first.getFullYear(), first.getMonth(), 1 - offset + index,
  ));
}

export function validTime(hour: string, minute: string): boolean {
  return /^\d{1,2}$/.test(hour) && /^\d{1,2}$/.test(minute)
    && Number(hour) <= 23 && Number(minute) <= 59;
}
