import assert from "node:assert/strict";
import test from "node:test";

import { localizedLauncherMessage } from "../src/launcher/presentation.mjs";

test("renders launcher messages from state and status instead of backend text", () => {
  assert.match(localizedLauncherMessage({ state: "ENVIRONMENT_ERROR", status: "error", service: "api" }), /后端依赖/);
  assert.equal(
    localizedLauncherMessage({
      state: "WAITING_FOR_API",
      status: "running",
      message: "Waiting for the API health check.",
    }),
    "正在初始化 API 与本地模型，首次启动可能需要约两分钟",
  );
  assert.equal(
    localizedLauncherMessage({ state: "WEB_TIMEOUT", status: "error", message: "English detail" }),
    "Web 页面未能在规定时间内准备完成",
  );
  assert.equal(
    localizedLauncherMessage({ state: "API_START_ERROR", status: "error", message: "Port 5100" }),
    "API 端口被占用或服务无法启动，请查看详细日志",
  );
});
