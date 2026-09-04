export const LAUNCHER_EVENT_PREFIX = "DHE_LAUNCHER_EVENT ";

export const launcherStates = Object.freeze([
  "IDLE",
  "CHECKING_ENVIRONMENT",
  "CHECKING_DATABASE",
  "STARTING_API",
  "WAITING_FOR_API",
  "STARTING_WEB",
  "WAITING_FOR_WEB",
  "READY",
  "ENVIRONMENT_ERROR",
  "MIGRATION_ERROR",
  "API_START_ERROR",
  "API_TIMEOUT",
  "WEB_START_ERROR",
  "WEB_TIMEOUT",
]);

export const launcherStatuses = Object.freeze(["running", "success", "error"]);

const stateSet = new Set(launcherStates);
const statusSet = new Set(launcherStatuses);
const errorStateSet = new Set(launcherStates.filter((state) => state.endsWith("_ERROR") || state.endsWith("_TIMEOUT")));
const progressStates = launcherStates.filter((state) => !errorStateSet.has(state) && state !== "IDLE");
const progressStateIndex = new Map(progressStates.map((state, index) => [state, index]));
const errorProgressState = Object.freeze({
  ENVIRONMENT_ERROR: "CHECKING_ENVIRONMENT",
  MIGRATION_ERROR: "CHECKING_DATABASE",
  API_START_ERROR: "STARTING_API",
  API_TIMEOUT: "WAITING_FOR_API",
  WEB_START_ERROR: "STARTING_WEB",
  WEB_TIMEOUT: "WAITING_FOR_WEB",
});

export function parseLauncherLine(line) {
  const normalized = String(line ?? "").trim();
  if (!normalized.startsWith(LAUNCHER_EVENT_PREFIX)) return null;

  const payload = normalized.slice(LAUNCHER_EVENT_PREFIX.length);
  let value;
  try {
    value = JSON.parse(payload);
  } catch {
    throw new Error("启动器事件不是有效 JSON");
  }
  return validateLauncherEvent(value);
}

export function validateLauncherEvent(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("启动器事件必须是对象");
  }
  if (value.version !== 1) throw new Error("不支持的启动器事件版本");
  if (!stateSet.has(value.state)) throw new Error("未知的启动器状态");
  if (!statusSet.has(value.status)) throw new Error("未知的启动器状态类型");
  if (errorStateSet.has(value.state) !== (value.status === "error")) {
    throw new Error("启动器状态与结果类型不匹配");
  }
  if (value.state === "READY" && value.status !== "success") {
    throw new Error("就绪状态必须是成功结果");
  }
  if (typeof value.message !== "string" || value.message.length > 500) {
    throw new Error("启动器事件说明无效");
  }
  if (value.service != null && !["api", "web", "database", "environment"].includes(value.service)) {
    throw new Error("启动器事件服务类型无效");
  }
  if (value.error_code != null && typeof value.error_code !== "string") {
    throw new Error("启动器错误代码无效");
  }
  if (value.status === "error" && value.error_code !== value.state) {
    throw new Error("启动器错误代码与状态不匹配");
  }

  return Object.freeze({
    version: 1,
    state: value.state,
    status: value.status,
    message: value.message,
    service: value.service ?? null,
    errorCode: value.error_code ?? null,
    timestamp: typeof value.timestamp === "string" ? value.timestamp : "",
    metadata: sanitizeMetadata(value.metadata),
  });
}

export function fallbackErrorEvent(errorCode, message) {
  const state = errorStateSet.has(errorCode) ? errorCode : "ENVIRONMENT_ERROR";
  return Object.freeze({
    version: 1,
    state,
    status: "error",
    message: String(message || "开发环境启动失败").slice(0, 500),
    service: null,
    errorCode: state,
    timestamp: new Date().toISOString(),
    metadata: Object.freeze({}),
  });
}

export class LauncherEventSequence {
  #currentIndex = -1;
  #currentComplete = false;
  #terminal = false;

  accept(event) {
    if (this.#terminal) throw new Error("启动器终态后不能继续发送事件");

    if (event.status === "error") {
      const failedIndex = progressStateIndex.get(errorProgressState[event.state]);
      if (failedIndex == null || failedIndex < this.#currentIndex || failedIndex > this.#currentIndex + 1) {
        throw new Error("启动器错误事件顺序无效");
      }
      this.#terminal = true;
      return event;
    }

    const nextIndex = progressStateIndex.get(event.state);
    if (nextIndex == null) throw new Error("启动器进度事件顺序无效");
    if (this.#currentIndex === -1) {
      if (nextIndex !== 0) throw new Error("启动器必须从环境检查开始");
      this.#currentIndex = nextIndex;
    } else if (nextIndex === this.#currentIndex) {
      if (this.#currentComplete && event.status === "running") {
        throw new Error("启动器阶段不能从完成回退到运行中");
      }
    } else if (nextIndex === this.#currentIndex + 1 && this.#currentComplete) {
      this.#currentIndex = nextIndex;
      this.#currentComplete = false;
    } else {
      throw new Error("启动器阶段顺序无效");
    }

    if (event.status === "success") this.#currentComplete = true;
    if (event.state === "READY") this.#terminal = true;
    return event;
  }
}

function sanitizeMetadata(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return Object.freeze({});
  const allowed = {};
  for (const key of ["reused", "created", "process_id", "skipped"]) {
    if (["boolean", "number", "string"].includes(typeof value[key])) allowed[key] = value[key];
  }
  return Object.freeze(allowed);
}
