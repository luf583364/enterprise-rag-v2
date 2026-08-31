import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./HomeView.vue", import.meta.url)), "utf-8");
const shellSource = readFileSync(
  fileURLToPath(new URL("../components/AppShell.vue", import.meta.url)),
  "utf-8",
);

describe("HomeView visual workspace", () => {
  it("keeps the four-card workspace and consumes the shared layered background", () => {
    expect(shellSource).toContain('class="workspace-atmosphere" aria-hidden="true"');
    expect(shellSource).toContain('class="workspace-grid"');
    expect(shellSource).toContain("workspace-orbit-a");
    expect(source).toContain("const exampleQuestions");
    expect(source).toContain('class="home-topbar"');
    expect(source).toContain('class="home-context"');
    expect(source).toContain('class="runtime-status"');
    expect(source).toContain('class="feature-grid"');
    expect(source).toContain('v-for="card in featureCards"');
    expect(shellSource).toContain("mask-image");
  });
});
