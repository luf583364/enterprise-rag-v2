import assert from "node:assert/strict";
import test from "node:test";

import { localizedLauncherMessage } from "../src/launcher/presentation.mjs";

test("renders launcher messages from state and status instead of backend text", () => {
  assert.equal(
    localizedLauncherMessage({
      state: "WAITING_FOR_API",
      status: "running",
      message: "Waiting for the API health check.",
    }),
    "正在等待 API 健康检查",
  );
  assert.equal(
    localizedLauncherMessage({ state: "WEB_TIMEOUT", status: "error", message: "English detail" }),
    "Web 页面未能在规定时间内准备完成",
  );
});
