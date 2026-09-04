import assert from "node:assert/strict";
import test from "node:test";

import { classifyNavigation, isTrustedLauncherUrl } from "../src/desktop/navigation.mjs";

test("allows only the configured Vite origin inside the desktop window", () => {
  assert.equal(classifyNavigation("http://127.0.0.1:5173/login"), "internal");
  assert.equal(classifyNavigation("http://127.0.0.1:5173/admin/users?page=2"), "internal");
  assert.equal(classifyNavigation("http://localhost:5173/login"), "external");
});

test("opens ordinary web links externally and blocks unsafe schemes", () => {
  assert.equal(classifyNavigation("https://example.com/docs"), "external");
  assert.equal(classifyNavigation("file:///C:/Windows/System32/config"), "blocked");
  assert.equal(classifyNavigation("javascript:alert(1)"), "blocked");
  assert.equal(classifyNavigation("not a url"), "blocked");
  assert.equal(classifyNavigation("http://user:secret@127.0.0.1:5173/login"), "blocked");
});

test("trusts only the exact local launcher document for privileged IPC", () => {
  const expected = "file:///E:/repo/apps/desktop/src/launcher/index.html";
  assert.equal(isTrustedLauncherUrl(expected, expected), true);
  assert.equal(isTrustedLauncherUrl(`${expected}#spoofed`, expected), false);
  assert.equal(isTrustedLauncherUrl("http://127.0.0.1:5173/login", expected), false);
  assert.equal(isTrustedLauncherUrl("file:///E:/repo/apps/desktop/src/launcher/other.html", expected), false);
});
