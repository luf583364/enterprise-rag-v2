import { describe, expect, it } from "vitest";
import { loginRedirectTarget } from "./loginRedirect";

describe("post-login destination", () => {
  it.each([undefined, null, [], ["/knowledge"], "/", "/?from=bookmark", "/login", "/login/", "/change-password", "/change-password/",
    "https://example.invalid", "//example.invalid", "/\\example.invalid"])(
    "restores dialogue without creating a session for a default or unsafe destination: %j", (target) => {
      expect(loginRedirectTarget(target)).toBe("/dialogue");
    },
  );

  it.each(["/knowledge", "/admin/model-config?tab=providers#details", "/dialogue?q=hello"])(
    "preserves an explicit internal destination: %s", (target) => {
      expect(loginRedirectTarget(target)).toBe(target);
    },
  );
});
