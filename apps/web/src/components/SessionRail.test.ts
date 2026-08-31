import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("SessionRail", () => {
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
});
