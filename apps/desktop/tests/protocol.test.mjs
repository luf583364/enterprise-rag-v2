import assert from "node:assert/strict";
import test from "node:test";

import {
  LAUNCHER_EVENT_PREFIX,
  LauncherEventSequence,
  fallbackErrorEvent,
  parseLauncherLine,
} from "../src/launcher/protocol.mjs";
import { redactLogLine } from "../src/desktop/launcher-process.mjs";

test("ignores ordinary PowerShell output", () => {
  assert.equal(parseLauncherLine("Backend is ready"), null);
});

test("parses and limits a structured launcher event", () => {
  const event = parseLauncherLine(
    `${LAUNCHER_EVENT_PREFIX}${JSON.stringify({
      version: 1,
      state: "WAITING_FOR_API",
      status: "running",
      message: "正在等待 API 健康检查",
      service: "api",
      error_code: null,
      timestamp: "2026-08-31T00:00:00.000Z",
      metadata: { reused: true, secret: "must-not-cross" },
    })}`,
  );

  assert.equal(event.state, "WAITING_FOR_API");
  assert.deepEqual(event.metadata, { reused: true });
});

test("rejects malformed or unknown events", () => {
  assert.throws(() => parseLauncherLine(`${LAUNCHER_EVENT_PREFIX}{oops`), /有效 JSON/);
  assert.throws(
    () =>
      parseLauncherLine(
        `${LAUNCHER_EVENT_PREFIX}${JSON.stringify({
          version: 1,
          state: "SOMETHING_ELSE",
          status: "running",
          message: "x",
        })}`,
      ),
    /未知的启动器状态/,
  );
  assert.throws(
    () =>
      parseLauncherLine(
        `${LAUNCHER_EVENT_PREFIX}${JSON.stringify({
          version: 1,
          state: "READY",
          status: "running",
          message: "not actually ready",
        })}`,
      ),
    /就绪状态必须是成功结果/,
  );
  assert.throws(
    () =>
      parseLauncherLine(
        `${LAUNCHER_EVENT_PREFIX}${JSON.stringify({
          version: 1,
          state: "API_TIMEOUT",
          status: "error",
          message: "timed out",
          error_code: "WEB_TIMEOUT",
        })}`,
      ),
    /错误代码与状态不匹配/,
  );
});

test("creates deterministic fallback errors", () => {
  const event = fallbackErrorEvent("API_TIMEOUT", "API 未就绪");
  assert.equal(event.state, "API_TIMEOUT");
  assert.equal(event.status, "error");
});

test("redacts common credential-shaped log fragments", () => {
  assert.equal(redactLogLine("token=secret-value next"), "token=[REDACTED] next");
  assert.equal(redactLogLine("password:letmein"), "password=[REDACTED]");
  assert.equal(redactLogLine("Authorization: Bearer secret.value"), "Authorization=[REDACTED]");
  assert.equal(redactLogLine('{"token":"secret-value","ok":true}'), "{token=[REDACTED],\"ok\":true}");
  assert.equal(
    redactLogLine("GET /callback?access_token=secret-value&mode=dev"),
    "GET /callback?access_token=[REDACTED]&mode=dev",
  );
});

test("accepts the launcher phase sequence and rejects regressions", () => {
  const sequence = new LauncherEventSequence();
  const event = (state, status) =>
    parseLauncherLine(
      `${LAUNCHER_EVENT_PREFIX}${JSON.stringify({ version: 1, state, status, message: state })}`,
    );

  for (const state of [
    "CHECKING_ENVIRONMENT",
    "CHECKING_DATABASE",
    "STARTING_API",
    "WAITING_FOR_API",
    "STARTING_WEB",
    "WAITING_FOR_WEB",
  ]) {
    sequence.accept(event(state, "running"));
    sequence.accept(event(state, "success"));
  }
  sequence.accept(event("READY", "success"));
  assert.throws(() => sequence.accept(event("READY", "success")), /终态后不能继续发送事件/);
});

test("rejects launcher phase regression before the terminal state", () => {
  const sequence = new LauncherEventSequence();
  const event = (state, status) =>
    parseLauncherLine(
      `${LAUNCHER_EVENT_PREFIX}${JSON.stringify({ version: 1, state, status, message: state })}`,
    );
  sequence.accept(event("CHECKING_ENVIRONMENT", "success"));
  sequence.accept(event("CHECKING_DATABASE", "success"));
  assert.throws(() => sequence.accept(event("CHECKING_ENVIRONMENT", "success")), /阶段顺序无效/);
});

test("accepts an API port failure detected during database preparation", () => {
  const sequence = new LauncherEventSequence();
  const event = (state, status) =>
    parseLauncherLine(
      `${LAUNCHER_EVENT_PREFIX}${JSON.stringify({
        version: 1,
        state,
        status,
        message: state,
        error_code: status === "error" ? state : null,
      })}`,
    );

  sequence.accept(event("CHECKING_ENVIRONMENT", "success"));
  sequence.accept(event("CHECKING_DATABASE", "running"));
  sequence.accept(event("API_START_ERROR", "error"));
});

test("maps non-error fallback codes to a valid environment error", () => {
  const event = fallbackErrorEvent("IDLE", "bad initial state");
  assert.equal(event.state, "ENVIRONMENT_ERROR");
  assert.equal(event.errorCode, "ENVIRONMENT_ERROR");
});
