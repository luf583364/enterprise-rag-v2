import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const identitySource = readFileSync(
  fileURLToPath(new URL("./WorkspaceIdentityActions.vue", import.meta.url)),
  "utf-8",
);
const shellSource = readFileSync(
  fileURLToPath(new URL("./AppShell.vue", import.meta.url)),
  "utf-8",
);
const consoleLayoutSource = readFileSync(
  fileURLToPath(new URL("../modules/console/layout/ConsoleLayout.vue", import.meta.url)),
  "utf-8",
);

describe("workspace identity action placement", () => {
  it("keeps global account entry points in the shared workspace shell", () => {
    expect(shellSource).toContain('class="app-topbar"');
    expect(shellSource).toContain('@click="openProfile"');
    expect(shellSource).toContain('@click="signOut"');
    expect(identitySource).toContain('aria-label="账户操作"');
    expect(identitySource).toContain("auth.hasCapability('system.runtime.read')");
    expect(identitySource).toContain('router.push("/admin/datasources")');
    expect(identitySource).toContain('router.push("/admin/profile")');
    expect(identitySource).toContain('router.replace("/login")');
  });

  it("does not inject global account controls into console pages", () => {
    expect(consoleLayoutSource).not.toContain("ConsoleTopbar");
    expect(consoleLayoutSource).not.toContain("WorkspaceIdentityActions");
  });
});
