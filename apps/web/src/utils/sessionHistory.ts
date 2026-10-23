import type { ChatSession } from "@/stores/sessions";

export function sessionHistoryTime(session: ChatSession): number {
  const time = Date.parse(session.updatedAt || session.createdAt);
  return Number.isFinite(time) && time > 0 ? time : -Infinity;
}

export function groupSessionHistory(sessions: ChatSession[], now = new Date()) {
  const today = new Date(now); today.setHours(0, 0, 0, 0);
  const tomorrow = new Date(today); tomorrow.setDate(tomorrow.getDate() + 1);
  const monday = new Date(today); monday.setDate(monday.getDate() - (monday.getDay() + 6) % 7);
  const groups = [
    { id: "today", label: "今天", sessions: [] as ChatSession[] },
    { id: "week", label: "本周", sessions: [] as ChatSession[] },
    { id: "earlier", label: "更早", sessions: [] as ChatSession[] },
    { id: "other", label: "其他对话", sessions: [] as ChatSession[] },
  ];
  for (const session of [...sessions].sort((a, b) => sessionHistoryTime(b) - sessionHistoryTime(a))) {
    const time = sessionHistoryTime(session);
    const index = !Number.isFinite(time) || time >= tomorrow.getTime() ? 3 :
      time >= today.getTime() ? 0 : time >= monday.getTime() ? 1 : 2;
    groups[index].sessions.push(session);
  }
  return groups.filter(group => group.sessions.length);
}

export function formatHistoryTime(session: ChatSession, now = new Date()): string {
  const time = sessionHistoryTime(session);
  if (!Number.isFinite(time)) return "时间未知";
  const date = new Date(time);
  const today = date.toDateString() === now.toDateString();
  return date.toLocaleString("zh-CN", today
    ? { hour: "2-digit", minute: "2-digit", hour12: false }
    : { month: "2-digit", day: "2-digit" });
}
