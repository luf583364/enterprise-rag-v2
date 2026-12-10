const DEFAULT_TIME_ZONE = "Asia/Shanghai";
const ONE_WEEK_MS = 7 * 24 * 60 * 60 * 1_000;

export function formatElapsedTime(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return "—";
  const total = Math.floor(ms / 1000);
  if (total < 60) return `${total} 秒`;
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  if (minutes < 60) return `${minutes} 分钟${seconds ? ` ${seconds} 秒` : ""}`;
  return `${Math.floor(minutes / 60)} 小时${minutes % 60 ? ` ${minutes % 60} 分钟` : ""}${seconds ? ` ${seconds} 秒` : ""}`;
}

export function formatDateTime24(
  value: string | null | undefined,
  timeZone = DEFAULT_TIME_ZONE,
  emptyValue = "-",
): string {
  if (!value) return emptyValue;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;

  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const values = Object.fromEntries(
    parts.filter((part) => part.type !== "literal").map((part) => [part.type, part.value]),
  );
  return `${values.year}-${values.month}-${values.day} ${values.hour}:${values.minute}:${values.second}`;
}

export function formatMessageTimestamp(
  value: string | null | undefined,
  timeZone = DEFAULT_TIME_ZONE,
  now = new Date(),
): string {
  if (!value) return "";
  const messageDate = new Date(value);
  if (Number.isNaN(messageDate.getTime())) return "";

  const messageParts = dateParts(messageDate, timeZone);
  const nowParts = dateParts(now, timeZone);
  const time = `${messageParts.hour}:${messageParts.minute}`;
  if (
    messageParts.year === nowParts.year &&
    messageParts.month === nowParts.month &&
    messageParts.day === nowParts.day
  ) {
    return time;
  }

  const elapsedMs = now.getTime() - messageDate.getTime();
  if (elapsedMs >= 0 && elapsedMs < ONE_WEEK_MS) {
    return `${messageParts.weekday} ${time}`;
  }
  return `${Number(messageParts.month)}月${Number(messageParts.day)}日 ${time}`;
}

function dateParts(date: Date, timeZone: string): Record<string, string> {
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  return Object.fromEntries(
    parts.filter((part) => part.type !== "literal").map((part) => [part.type, part.value]),
  );
}
