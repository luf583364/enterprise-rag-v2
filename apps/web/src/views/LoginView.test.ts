import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./LoginView.vue", import.meta.url)), "utf-8");

describe("LoginView", () => {
  it("submits an actual username/password login and never asks for an API key", () => {
    expect(source).toContain("auth.login(username.value.trim(), password.value)");
    expect(source).toContain('autocomplete="username"');
    expect(source).toContain('autocomplete="current-password"');
    expect(source).not.toContain("X-API-Key");
    expect(source).not.toContain("sessionStorage");
  });
});
