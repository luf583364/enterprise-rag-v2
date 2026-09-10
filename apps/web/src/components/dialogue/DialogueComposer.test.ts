import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("DialogueComposer focus treatment", () => {
  it("keeps the editor focus state restrained without an inner focus ring", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueComposer.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain(".composer-card:focus-within");
    expect(source).toContain("border-color: rgba(47, 123, 93, 0.42)");
    expect(source).toContain("textarea:focus-visible");
    expect(source).toContain("box-shadow: none");
  });

  it("keeps selected attachments at a compact content width", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueComposer.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("display: flex");
    expect(source).toContain("flex-wrap: wrap");
    expect(source).toContain("flex: 0 1 220px");
    expect(source).toContain("width: min(220px, 100%)");
    expect(source).toContain("removeAttachment");
    expect(source).toContain("attachment.status === 'ready'");
    expect(source).toContain("attachment.status === 'processing'");
    expect(source).toContain("chatAttachmentStageLabel");
    expect(source).toContain("刷新状态");
    expect(source).toContain("图片、PDF、Word、Excel 或文本");
  });

  it("uses the shared upload suffix list for the file picker", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueComposer.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain('from "@/utils/uploadFileValidation"');
    expect(source).toContain("`${UPLOAD_FILE_ACCEPT},image/png,image/jpeg,application/pdf`");
  });

  it("asks for conclusion-first report formatting without decorative quote marks", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueComposer.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("请先给出结论");
    expect(source).toContain("文件概览、核心发现和行动建议");
    expect(source).not.toContain("`“${attachment.name}”`");
    expect(source).not.toContain("【文件概述】");
  });
});
