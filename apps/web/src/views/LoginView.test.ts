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

  it("uses the supplied brand seal in the existing left-side brand position", () => {
    expect(source).toContain('import brandSealUrl from "@/assets/dhe-brand-seal-transparent.png"');
    expect(source).toContain('<img :src="brandSealUrl" alt="东华能源标识" />');
  });

  it("keeps the desktop login composition wide enough for the two-line brand statement", () => {
    expect(source).toContain("gap: clamp(64px, 5.2vw, 96px)");
    expect(source).toContain("h1 { max-width: 636px");
    expect(source).toContain("font-size: clamp(40px, 2.7vw, 48px)");
  });

    it("adds a subtle motion background with an accessible reduced-motion fallback", () => {
      expect(source).toContain('class="login-background" aria-hidden="true"');
      expect(source).toContain("class=\"ambient-grid\"");
      expect(source).toContain('class="card-aura"');
      expect(source).toContain("login-card-orbit");
      expect(source).toContain("@media (prefers-reduced-motion: reduce)");
      expect(source).toContain("animation: none");
    });
});
