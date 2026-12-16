import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { createSSRApp } from "vue";
import { renderToString } from "vue/server-renderer";
import SessionRail from "./SessionRail.vue";

describe("SessionRail", () => {
  it("opts into grouped history while keeping the existing ungrouped caller behavior", async () => {
    const props = { sessions: [{ id: "history", title: "Existing conversation", type: "dialogue" as const, createdAt: new Date().toISOString() }],
      renameSession: async () => true,
      activeSessionId: "history", actionsLocked: false, navigationLocked: false, unreadSessionIds: [], title: "对话", description: "" };
    const grouped = await renderToString(createSSRApp(SessionRail, { ...props, groupByDate: true }));
    const existing = await renderToString(createSSRApp(SessionRail, props));
    expect(grouped).toMatch(/class="session-group-title"[^>]*>今天/);
    expect(grouped).toContain('aria-current="true"');
    expect(existing).not.toContain('class="session-group-title"');
    expect(existing).toContain("Existing conversation");
  });
  it("keeps session navigation separate from actions and renders the unread dot", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./SessionRail.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain(":disabled=\"navigationLocked && session.id !== activeSessionId\"");
    expect(source).toContain("unreadSessionIdSet.has(session.id)");
    expect(source).toContain('aria-label="有未读回答"');
    expect(source).toContain(".session-unread-dot");
    expect(source).not.toContain("正在生成，暂时不能切换会话");
  });

  it("moves workspace settings behind an accessible sliders button", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./SessionRail.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("SlidersHorizontal");
    expect(source).toContain('aria-label="对话偏好设置"');
    expect(source).toContain(':aria-expanded="controlsOpen"');
    expect(source).toContain('id="dialogue-workspace-settings"');
    expect(source).toContain('class="rail-controls-popover"');
    expect(source).toContain('@click="toggleControls"');
    expect(source).toContain('v-if="controlsOpen"');
    expect(source).toContain('@keydown.esc="closeControls"');
    expect(source).not.toContain('class="rail-controls"');
  });

  it("shows complete session metadata on hover and keyboard focus", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./SessionRail.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain('@mouseenter="showSessionPreview(session, $event)"');
    expect(source).toContain('@mouseleave="closeSessionPreview(session.id)"');
    expect(source).toContain('@focus="showSessionPreview(session, $event)"');
    expect(source).toContain('@blur="closeSessionPreview(session.id)"');
    expect(source).toContain(':aria-describedby="sessionPreview?.id === session.id');
    expect(source).toContain('id="session-detail-preview"');
    expect(source).toContain('role="tooltip"');
    expect(source).toContain("{{ sessionPreview.title }}");
    expect(source).toContain("formatSessionDetailTime(sessionPreview)");
    expect(source).toContain("sessionPreviewStatus");
  });
});
