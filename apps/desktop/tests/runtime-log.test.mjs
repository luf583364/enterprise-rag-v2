import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import { createRuntimeLogSession } from "../src/desktop/runtime-log.mjs";

test("creates a durable, session-scoped desktop log directory with log references", (context) => {
  const repositoryRoot = fs.mkdtempSync(path.join(os.tmpdir(), "dhe-runtime-log-"));
  context.after(() => fs.rmSync(repositoryRoot, { recursive: true, force: true }));

  const session = createRuntimeLogSession({
    repositoryRoot,
    now: new Date("2026-09-03T08:15:30.123Z"),
    processId: 42,
  });

  assert.equal(session.sessionId, "20260903T081530Z-42");
  assert.equal(session.logFilePath, path.join(session.directory, "launcher.log"));
  const manifest = JSON.parse(fs.readFileSync(session.manifestPath, "utf8"));
  assert.equal(manifest.session_id, session.sessionId);
  assert.equal(manifest.service_logs.api_stderr, "api.stderr.log");
  assert.equal(manifest.action_audit_directory, path.join("..", "..", "query_log"));
});
