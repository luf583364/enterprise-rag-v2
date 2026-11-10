import { describe, expect, it } from "vitest";
import type { ChatSession } from "@/stores/sessions";
import { formatHistoryTime, groupSessionHistory, sessionHistoryTime } from "./sessionHistory";

const now = new Date(2026, 9, 22, 12);
function session(id: string, day: number, hour = 8): ChatSession {
  return { id, title: id, type: "dialogue", createdAt: new Date(2026, 9, day, hour, 5).toISOString() };
}

describe("conversation history presentation", () => {
  it("groups actual timestamps by local day and Monday-based week without mutating the list", () => {
    const sessions = [session("sunday", 18), session("today", 22), session("monday", 19)];
    expect(groupSessionHistory(sessions, now).map(group => [group.label, group.sessions.map(item => item.id)]))
      .toEqual([["今天", ["today"]], ["本周", ["monday"]], ["更早", ["sunday"]]]);
    expect(sessions.map(item => item.id)).toEqual(["sunday", "today", "monday"]);
  });

  it("uses server-provided update time and sorts the latest activity first", () => {
    const old = { ...session("resumed", 1), updatedAt: new Date(2026, 9, 22, 11).toISOString() };
    const groups = groupSessionHistory([session("early", 22, 8), old], now);
    expect(groups[0].sessions.map(item => item.id)).toEqual(["resumed", "early"]);
    expect(sessionHistoryTime(old)).toBe(Date.parse(old.updatedAt));
  });

  it("handles midnight, unknown/default and future dates explicitly", () => {
    const invalid = { ...session("invalid", 1), createdAt: "unavailable" };
    const placeholder = { ...session("placeholder", 1), createdAt: new Date(0).toISOString() };
    expect(groupSessionHistory([session("midnight", 22, 0), invalid, placeholder, session("future", 23)], now)
      .map(group => [group.label, group.sessions.map(item => item.id)]))
      .toEqual([["今天", ["midnight"]], ["其他对话", ["future", "invalid", "placeholder"]]]);
    expect(formatHistoryTime(invalid, now)).toBe("时间未知");
  });

  it("shows a clock for today and a date for previous conversations", () => {
    expect(formatHistoryTime(session("today", 22), now)).toBe("08:05");
    expect(formatHistoryTime(session("earlier", 21), now)).toMatch(/10\D21/);
  });
});
