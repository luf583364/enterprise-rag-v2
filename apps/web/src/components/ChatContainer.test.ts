import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./ChatContainer.vue", import.meta.url)),
  "utf8",
);

describe("ChatContainer", () => {
  it("opens a conversation and a switched message source at the latest message", () => {
    expect(source).toContain("onMounted(() => {");
    expect(source).toContain("void scrollToBottomIfNeeded(true);");
    expect(source).toContain("() => props.messages,");
    expect(source).toContain("scrollContainer.scrollTo({ top: scrollContainer.scrollHeight, behavior });");
  });

  it("provides an opt-in desktop conversation navigator with previews and message jumps", () => {
    expect(source).toContain("showConversationNavigator?: boolean");
    expect(source).toContain('aria-label="对话预览导航"');
    expect(source).toContain("conversation-navigator__preview");
    expect(source).toContain("function navigateToMessage(messageId: string)");
    expect(source).toContain("navigatorAvailable.value = el.clientWidth >= 1180;");
    expect(source).toContain('props.messages.filter((message) => message.role === "user")');
    expect(source).toContain("const span = Math.min(74, Math.max(0, (userMessages.length - 1) * 9));");
    expect(source).toContain("navigatorEntries.value.length > 0");
  });

  it("keeps the dense navigator narrow, proximity-revealed, and wheel-recoverable", () => {
    expect(source).toContain("const NAVIGATOR_SNAP_RADIUS = 32;");
    expect(source).toContain("const NAVIGATOR_AUTO_HIDE_THRESHOLD = 12;");
    expect(source).toContain("const NAVIGATOR_REVEAL_MS = 1400;");
    expect(source).toContain("function revealNavigatorFromWheel");
    expect(source).toContain('@wheel.passive="revealNavigatorFromWheel"');
    expect(source).toContain("'is-crowded': navigatorIsCrowded");
    expect(source).toContain("'is-revealed': navigatorRevealed");
    expect(source).toContain(".conversation-navigator.is-crowded:not(.is-revealed)");
    expect(source).toContain("width: 22px;");
    expect(source).toContain("opacity: 0;");
  });

  it("snaps pointer previews to nearby conversation marks with a larger hit area", () => {
    expect(source).toContain("function previewNearestNavigatorEntry");
    expect(source).toContain('@pointermove="previewNearestNavigatorEntry"');
    expect(source).toContain("@pointerenter");
    expect(source).toContain("@pointerleave");
    expect(source).toContain('@click.self="navigateToPreviewedMessage"');
    expect(source).toContain("height: 22px;");
    expect(source).toContain("conversation-navigator__mark.is-previewed");
    expect(source).not.toContain("background: rgba(47, 109, 85, 0.06)");
    expect(source).not.toContain("background: rgba(47, 109, 85, 0.1)");
    expect(source).not.toContain("box-shadow: 0 0 0 3px");
  });
});
