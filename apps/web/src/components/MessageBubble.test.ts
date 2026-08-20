import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("MessageBubble retrieval activity", () => {
  it("shows an animated retrieval state only while the assistant is streaming", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./MessageBubble.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain('message.activity === "retrieving"');
    expect(source).toContain("!hasRenderableContent.value");
    expect(source).toContain('class="wave-dots"');
    expect(source).toContain("openProcessing: [message: ChatMessage]");
    expect(source).toContain("@click=\"emit('openProcessing', message)\"");
    expect(source).toContain("animation: dot-wave");
    expect(source).toContain("@keyframes dot-wave");
    expect(source).not.toContain("usesBusinessRenderer");
    expect(source).not.toContain("BusinessMessageRenderer");
    expect(source).toContain('v-if="message.table && !message.answerView"');
    expect(source).toContain('v-if="message.answerView"');
    expect(source).toContain(':view-model="message.answerView"');
    expect(source).toContain(
      ':progressive="message.table.presentation?.progressive_reveal ?? false"',
    );
    expect(source).toContain(
      ':row-batch-size="message.table.presentation?.row_batch_size ?? 1"',
    );
  });
});
